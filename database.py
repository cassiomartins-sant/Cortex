"""SQLite simples — tarefas, finanças, ideias, compromissos."""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_DB_PATH: Path | None = None


def configure(db_path: str | Path) -> None:
    global _DB_PATH
    _DB_PATH = Path(db_path)
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)


def _path() -> Path:
    if _DB_PATH is None:
        configure("./data/cortex.db")
    assert _DB_PATH is not None
    return _DB_PATH


def tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TIMEZONE", "America/Sao_Paulo"))


def agora_local() -> datetime:
    return datetime.now(tz())


def _agora_str() -> str:
    return agora_local().strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def _conn():
    conn = sqlite3.connect(_path())
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


_DIAS_PT = (
    "Segunda-feira",
    "Terça-feira",
    "Quarta-feira",
    "Quinta-feira",
    "Sexta-feira",
    "Sábado",
    "Domingo",
)


def _normalizar_data_hora(data_hora: str) -> str:
    """Aceita 'YYYY-MM-DD HH:MM' ou 'YYYY-MM-DD HH:MM:SS' → minuto exato."""
    raw = data_hora.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw, fmt)
            return dt.strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    raise ValueError("data_hora inválida; use YYYY-MM-DD HH:MM")


def parse_data_hora_local(data_hora: str) -> datetime:
    """Interpreta data_hora no fuso configurado (minuto exato)."""
    canon = _normalizar_data_hora(data_hora)
    dt = datetime.strptime(canon, "%Y-%m-%d %H:%M")
    return dt.replace(tzinfo=tz())


def contexto_data_hora() -> str:
    """Linha para o system prompt do LLM."""
    agora = agora_local().replace(second=0, microsecond=0)
    nome_tz = os.environ.get("TIMEZONE", "America/Sao_Paulo")
    return (
        f"Data e hora atual: {_DIAS_PT[agora.weekday()]}, "
        f"{agora.strftime('%Y-%m-%d %H:%M')} ({nome_tz})"
    )


def validar_compromisso_futuro(data_hora: str) -> str:
    """Retorna data_hora normalizada ou levanta ValueError com mensagem clara."""
    canon = _normalizar_data_hora(data_hora)
    quando = parse_data_hora_local(canon)
    agora = agora_local().replace(second=0, microsecond=0)
    if quando < agora:
        raise ValueError(
            f"data_hora no passado ({canon}). Agora é {contexto_data_hora()}. "
            "Recalcule 'hoje'/'amanhã' e use YYYY-MM-DD HH:MM no futuro."
        )
    return canon


def init_db() -> None:
    with _conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tarefas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                descricao TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                criada_em TEXT NOT NULL,
                concluida_em TEXT,
                prioridade TEXT NOT NULL DEFAULT 'media',
                dificuldade TEXT NOT NULL DEFAULT 'media',
                tempo_estimado_min INTEGER
            );
            CREATE TABLE IF NOT EXISTS financas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                descricao TEXT NOT NULL,
                valor REAL NOT NULL,
                categoria TEXT,
                tipo TEXT NOT NULL,
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ideias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conteudo TEXT NOT NULL,
                projeto TEXT NOT NULL DEFAULT 'Geral',
                data TEXT NOT NULL,
                prioridade TEXT NOT NULL DEFAULT 'media',
                dificuldade TEXT NOT NULL DEFAULT 'media',
                tempo_estimado_min INTEGER
            );
            CREATE TABLE IF NOT EXISTS compromissos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                titulo TEXT NOT NULL,
                data_hora TEXT NOT NULL,
                tipo TEXT NOT NULL CHECK (tipo IN ('pacto', 'evento')),
                avisado INTEGER NOT NULL DEFAULT 0,
                concluido INTEGER NOT NULL DEFAULT 0,
                instrucao_execucao TEXT
            );
            CREATE TABLE IF NOT EXISTS rotinas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                titulo TEXT NOT NULL,
                horario TEXT NOT NULL,
                dias_semana TEXT NOT NULL,
                antecedencia_min INTEGER NOT NULL DEFAULT 10,
                ultimo_aviso_data TEXT
            );
            CREATE TABLE IF NOT EXISTS memoria_permanente (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                categoria TEXT NOT NULL,
                fato TEXT NOT NULL,
                criado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS historico_chat (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                criado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (
                chave TEXT PRIMARY KEY,
                valor TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS regras_comportamento (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                regra TEXT NOT NULL,
                ativa INTEGER NOT NULL DEFAULT 1,
                criada_em TEXT NOT NULL
            );
            """
        )
        for stmt in (
            "ALTER TABLE tarefas ADD COLUMN concluida_em TEXT",
            "ALTER TABLE ideias ADD COLUMN projeto TEXT NOT NULL DEFAULT 'Geral'",
            "ALTER TABLE compromissos ADD COLUMN instrucao_execucao TEXT",
            "ALTER TABLE tarefas ADD COLUMN prioridade TEXT NOT NULL DEFAULT 'media'",
            "ALTER TABLE tarefas ADD COLUMN dificuldade TEXT NOT NULL DEFAULT 'media'",
            "ALTER TABLE tarefas ADD COLUMN tempo_estimado_min INTEGER",
            "ALTER TABLE ideias ADD COLUMN prioridade TEXT NOT NULL DEFAULT 'media'",
            "ALTER TABLE ideias ADD COLUMN dificuldade TEXT NOT NULL DEFAULT 'media'",
            "ALTER TABLE ideias ADD COLUMN tempo_estimado_min INTEGER",
        ):
            try:
                conn.execute(stmt)
            except sqlite3.OperationalError:
                pass


# --- Tarefas ---


def _norm_nivel(val: str | None, campo: str) -> str:
    v = (val or "media").lower().strip()
    if v not in ("baixa", "media", "alta"):
        raise ValueError(f"{campo} deve ser baixa, media ou alta")
    return v


def add_tarefa(
    descricao: str,
    prioridade: str = "media",
    dificuldade: str = "media",
    tempo_estimado_min: int | None = None,
) -> int:
    pri = _norm_nivel(prioridade, "prioridade")
    dif = _norm_nivel(dificuldade, "dificuldade")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO tarefas (
                descricao, status, criada_em, prioridade, dificuldade, tempo_estimado_min
            )
            VALUES (?, 'pendente', ?, ?, ?, ?)
            """,
            (descricao.strip(), _agora_str(), pri, dif, tempo_estimado_min),
        )
        return int(cur.lastrowid)


def listar_tarefas_pendentes(limit: int = 50) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, descricao, status, criada_em, prioridade, dificuldade, tempo_estimado_min
            FROM tarefas
            WHERE status = 'pendente'
            ORDER BY id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def concluir_tarefa(tarefa_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            """
            UPDATE tarefas SET status = 'concluida', concluida_em = ?
            WHERE id = ? AND status = 'pendente'
            """,
            (_agora_str(), tarefa_id),
        )
        return cur.rowcount > 0


def escolher_tarefa_foco() -> dict[str, Any] | None:
    """Prioriza pacto de hoje; senão tarefa pendente mais simples."""
    hoje = agora_local().strftime("%Y-%m-%d")
    with _conn() as conn:
        pacto = conn.execute(
            """
            SELECT id, titulo AS descricao, data_hora, tipo, concluido
            FROM compromissos
            WHERE tipo = 'pacto' AND concluido = 0 AND data_hora LIKE ?
            ORDER BY data_hora ASC
            LIMIT 1
            """,
            (f"{hoje}%",),
        ).fetchone()
        if pacto:
            row = dict(pacto)
            row["origem"] = "pacto"
            return row

        row = conn.execute(
            """
            SELECT id, descricao, status, criada_em FROM tarefas
            WHERE status = 'pendente'
            ORDER BY LENGTH(descricao) ASC, id ASC
            LIMIT 1
            """
        ).fetchone()
    if row:
        out = dict(row)
        out["origem"] = "tarefa"
        return out
    return None


# --- Finanças ---


def add_financa(
    descricao: str,
    valor: float,
    tipo: str,
    categoria: str | None = None,
) -> int:
    tipo = tipo.lower().strip()
    if tipo not in ("entrada", "saida"):
        raise ValueError("tipo deve ser 'entrada' ou 'saida'")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO financas (descricao, valor, categoria, tipo, data)
            VALUES (?, ?, ?, ?, ?)
            """,
            (descricao.strip(), float(valor), categoria, tipo, _agora_str()),
        )
        return int(cur.lastrowid)


def listar_financas_recentes(limit: int = 10) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, descricao, valor, categoria, tipo, data FROM financas
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# --- Ideias ---


def add_ideia(
    conteudo: str,
    projeto: str = "Geral",
    prioridade: str = "media",
    dificuldade: str = "media",
    tempo_estimado_min: int | None = None,
) -> int:
    projeto = (projeto or "Geral").strip() or "Geral"
    pri = _norm_nivel(prioridade, "prioridade")
    dif = _norm_nivel(dificuldade, "dificuldade")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO ideias (conteudo, projeto, data, prioridade, dificuldade, tempo_estimado_min)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (conteudo.strip(), projeto, _agora_str(), pri, dif, tempo_estimado_min),
        )
        return int(cur.lastrowid)


def listar_ideias_recentes(limit: int = 10, projeto: str | None = None) -> list[dict[str, Any]]:
    with _conn() as conn:
        if projeto:
            rows = conn.execute(
                """
                SELECT id, conteudo, projeto, data, prioridade, dificuldade, tempo_estimado_min
                FROM ideias
                WHERE projeto = ?
                ORDER BY id DESC LIMIT ?
                """,
                (projeto.strip(), limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, conteudo, projeto, data, prioridade, dificuldade, tempo_estimado_min
                FROM ideias ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]


# --- Compromissos ---


def add_compromisso(
    titulo: str,
    data_hora: str,
    tipo: str,
    instrucao_execucao: str | None = None,
) -> int:
    tipo = tipo.lower().strip()
    if tipo not in ("pacto", "evento"):
        raise ValueError("tipo deve ser 'pacto' ou 'evento'")
    dh = validar_compromisso_futuro(data_hora)
    instr = (instrucao_execucao or "").strip() or None
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO compromissos (
                titulo, data_hora, tipo, avisado, concluido, instrucao_execucao
            )
            VALUES (?, ?, ?, 0, 0, ?)
            """,
            (titulo.strip(), dh, tipo, instr),
        )
        return int(cur.lastrowid)


def firmar_pacto(
    titulo: str,
    data_hora: str,
    instrucao_execucao: str | None = None,
) -> int:
    return add_compromisso(titulo, data_hora, "pacto", instrucao_execucao)


def agendar_evento(
    titulo: str,
    data_hora: str,
    instrucao_execucao: str | None = None,
) -> int:
    return add_compromisso(titulo, data_hora, "evento", instrucao_execucao)


def listar_compromissos_proximos(limit: int = 20) -> list[dict[str, Any]]:
    agora = agora_local().strftime("%Y-%m-%d %H:%M")
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, titulo, data_hora, tipo, avisado, concluido, instrucao_execucao
            FROM compromissos
            WHERE concluido = 0 AND data_hora >= ?
            ORDER BY data_hora ASC
            LIMIT ?
            """,
            (agora, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def concluir_compromisso(compromisso_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE compromissos SET concluido = 1 WHERE id = ? AND concluido = 0",
            (compromisso_id,),
        )
        return cur.rowcount > 0


def marcar_avisado(compromisso_id: int) -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE compromissos SET avisado = 1 WHERE id = ?",
            (compromisso_id,),
        )


def _expirar_pactos_fora_janela(janela_minutos: int) -> None:
    """Marca avisado em pactos antigos (> janela após o horário) para não disparar depois."""
    agora = agora_local().replace(second=0, microsecond=0)
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, data_hora FROM compromissos
            WHERE tipo = 'pacto' AND concluido = 0 AND avisado = 0
            """
        ).fetchall()
        for row in rows:
            marcado = parse_data_hora_local(row["data_hora"]) + timedelta(minutes=janela_minutos)
            if marcado < agora:
                conn.execute(
                    "UPDATE compromissos SET avisado = 1 WHERE id = ?",
                    (int(row["id"]),),
                )


def pactos_para_encontro(janela_minutos: int = 15) -> list[dict[str, Any]]:
    """Pactos no horário: entre data_hora e data_hora + janela (fuso local)."""
    _expirar_pactos_fora_janela(janela_minutos)
    agora = agora_local().replace(second=0, microsecond=0)
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, titulo, data_hora, tipo, avisado, concluido, instrucao_execucao
            FROM compromissos
            WHERE tipo = 'pacto' AND concluido = 0 AND avisado = 0
            ORDER BY data_hora ASC
            """
        ).fetchall()
    elegiveis: list[dict[str, Any]] = []
    for row in rows:
        inicio = parse_data_hora_local(row["data_hora"])
        fim = inicio + timedelta(minutes=janela_minutos)
        if inicio <= agora <= fim:
            elegiveis.append(dict(row))
    return elegiveis


def eventos_para_lembrete(minutos: int = 30) -> list[dict[str, Any]]:
    """Eventos nos próximos N minutos, ainda não avisados (comparação com datetime local)."""
    agora = agora_local().replace(second=0, microsecond=0)
    limite = agora + timedelta(minutes=minutos)
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, titulo, data_hora, tipo, avisado, concluido
            FROM compromissos
            WHERE tipo = 'evento' AND concluido = 0 AND avisado = 0
            ORDER BY data_hora ASC
            """
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        quando = parse_data_hora_local(row["data_hora"])
        if agora < quando <= limite:
            out.append(dict(row))
    return out


def _prefixo_dia(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d")


def resumo_do_dia() -> dict[str, Any]:
    hoje = agora_local()
    amanha = hoje + timedelta(days=1)
    p_hoje = _prefixo_dia(hoje) + "%"
    p_amanha = _prefixo_dia(amanha) + "%"

    with _conn() as conn:
        tarefas_concluidas = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, descricao, concluida_em FROM tarefas
                WHERE status = 'concluida' AND concluida_em LIKE ?
                ORDER BY concluida_em DESC
                """,
                (p_hoje,),
            ).fetchall()
        ]
        pactos_concluidos = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, titulo, data_hora FROM compromissos
                WHERE tipo = 'pacto' AND concluido = 1 AND data_hora LIKE ?
                """,
                (p_hoje,),
            ).fetchall()
        ]
        financas_hoje = [
            dict(r)
            for r in conn.execute(
                "SELECT id, descricao, valor, tipo, categoria FROM financas WHERE data LIKE ?",
                (p_hoje,),
            ).fetchall()
        ]
        ideias_hoje = [
            dict(r)
            for r in conn.execute(
                "SELECT id, conteudo FROM ideias WHERE data LIKE ?",
                (p_hoje,),
            ).fetchall()
        ]
        tarefas_pendentes = [
            dict(r)
            for r in conn.execute(
                "SELECT id, descricao FROM tarefas WHERE status = 'pendente' ORDER BY id ASC LIMIT 30"
            ).fetchall()
        ]
        amanha_agenda = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, titulo, data_hora, tipo FROM compromissos
                WHERE concluido = 0 AND data_hora LIKE ?
                ORDER BY data_hora ASC
                """,
                (p_amanha,),
            ).fetchall()
        ]
        pactos_hoje_abertos = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, titulo, data_hora FROM compromissos
                WHERE tipo = 'pacto' AND concluido = 0 AND data_hora LIKE ?
                """,
                (p_hoje,),
            ).fetchall()
        ]

    return {
        "data_referencia": hoje.strftime("%Y-%m-%d %H:%M"),
        "timezone": str(tz()),
        "tarefas_concluidas_hoje": tarefas_concluidas,
        "pactos_concluidos_hoje": pactos_concluidos,
        "financas_hoje": financas_hoje,
        "ideias_salvas_hoje": ideias_hoje,
        "tarefas_pendentes": tarefas_pendentes,
        "pactos_hoje_abertos": pactos_hoje_abertos,
        "agendado_amanha": amanha_agenda,
    }


# --- Meta / atividade ---

_META_ULTIMA_MSG = "ultima_mensagem_usuario"


def registrar_mensagem_usuario() -> None:
    set_meta(_META_ULTIMA_MSG, _agora_str())


def usuario_ativo_recente(minutos: int = 15) -> bool:
    raw = get_meta(_META_ULTIMA_MSG)
    if not raw:
        return False
    try:
        ts = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=tz())
    except ValueError:
        return False
    return agora_local() - ts < timedelta(minutes=minutos)


def set_meta(chave: str, valor: str) -> None:
    with _conn() as conn:
        conn.execute(
            """
            INSERT INTO meta (chave, valor) VALUES (?, ?)
            ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor
            """,
            (chave, valor),
        )


def get_meta(chave: str) -> str | None:
    with _conn() as conn:
        row = conn.execute("SELECT valor FROM meta WHERE chave = ?", (chave,)).fetchone()
    return str(row["valor"]) if row else None


# --- Confirmação de regras aprendidas ---

_META_REGRA_CONFIRM = "regra_confirm_ok"
_META_REGRA_PEND_ACAO = "regra_pendente_acao"
_META_REGRA_PEND_TXT = "regra_pendente_texto"
_META_REGRA_PEND_ID = "regra_pendente_id"


def registrar_pendente_regra(acao: str, texto: str, regra_id: int | None = None) -> None:
    set_meta(_META_REGRA_PEND_ACAO, acao)
    set_meta(_META_REGRA_PEND_TXT, texto)
    if regra_id is not None:
        set_meta(_META_REGRA_PEND_ID, str(regra_id))
    else:
        delete_meta(_META_REGRA_PEND_ID)


def liberar_confirmacao_regra() -> None:
    set_meta(_META_REGRA_CONFIRM, "1")


def regra_confirmacao_liberada() -> bool:
    return get_meta(_META_REGRA_CONFIRM) == "1"


def consumir_confirmacao_regra() -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM meta WHERE chave = ?", (_META_REGRA_CONFIRM,))


def delete_meta(chave: str) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM meta WHERE chave = ?", (chave,))


def limpar_pendente_regra() -> None:
    for k in (_META_REGRA_PEND_ACAO, _META_REGRA_PEND_TXT, _META_REGRA_PEND_ID):
        delete_meta(k)


def pendente_regra() -> dict[str, Any] | None:
    acao = get_meta(_META_REGRA_PEND_ACAO)
    if not acao:
        return None
    out: dict[str, Any] = {"acao": acao, "texto": get_meta(_META_REGRA_PEND_TXT) or ""}
    rid = get_meta(_META_REGRA_PEND_ID)
    if rid:
        out["regra_id"] = int(rid)
    return out


# --- Regras aprendidas ---


def obter_regra(regra_id: int) -> dict[str, Any] | None:
    with _conn() as conn:
        row = conn.execute(
            "SELECT id, regra, ativa, criada_em FROM regras_comportamento WHERE id = ?",
            (regra_id,),
        ).fetchone()
    return dict(row) if row else None


def listar_regras(apenas_ativas: bool = True) -> list[dict[str, Any]]:
    with _conn() as conn:
        if apenas_ativas:
            rows = conn.execute(
                """
                SELECT id, regra, ativa, criada_em FROM regras_comportamento
                WHERE ativa = 1 ORDER BY id ASC
                """
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, regra, ativa, criada_em FROM regras_comportamento ORDER BY id ASC"
            ).fetchall()
    return [dict(r) for r in rows]


def adicionar_regra(regra: str) -> int:
    texto = regra.strip()
    if not texto:
        raise ValueError("regra vazia")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO regras_comportamento (regra, ativa, criada_em)
            VALUES (?, 1, ?)
            """,
            (texto, _agora_str()),
        )
        return int(cur.lastrowid)


def desativar_regra(regra_id: int) -> bool:
    with _conn() as conn:
        cur = conn.execute(
            "UPDATE regras_comportamento SET ativa = 0 WHERE id = ? AND ativa = 1",
            (regra_id,),
        )
        return cur.rowcount > 0


def bloco_regras_operacionais() -> str:
    regras = listar_regras(apenas_ativas=True)
    if not regras:
        return "REGRAS OPERACIONAIS APROVADAS PELO USUÁRIO: (nenhuma ainda)"
    linhas = [f"{r['id']}. {r['regra']}" for r in regras]
    return "REGRAS OPERACIONAIS APROVADAS PELO USUÁRIO:\n" + "\n".join(linhas)


def _fim_expediente_local() -> datetime:
    """Lê memoria_permanente ou padrão 18:00."""
    hora, minuto = 18, 0
    for item in listar_memoria_permanente():
        blob = f"{item['categoria']} {item['fato']}".lower()
        if "expediente" in blob or "fim do trabalho" in blob:
            m = re.search(r"(\d{1,2}):(\d{2})", item["fato"])
            if m:
                hora, minuto = int(m.group(1)), int(m.group(2))
                break
    agora = agora_local()
    return agora.replace(hour=hora, minute=minuto, second=0, microsecond=0)


def analisar_tempo_livre() -> dict[str, Any]:
    agora = agora_local().replace(second=0, microsecond=0)
    hoje = agora.strftime("%Y-%m-%d")
    fim_exp = _fim_expediente_local()
    minutos_ate_fim = max(0, int((fim_exp - agora).total_seconds() // 60)) if fim_exp > agora else 0

    compromissos = listar_compromissos_proximos(30)
    compromissos_hoje = [
        c for c in compromissos if str(c.get("data_hora", "")).startswith(hoje)
    ]
    tarefas = listar_tarefas_pendentes(50)
    ideias = listar_ideias_recentes(30)

    return {
        "agora": contexto_data_hora(),
        "fim_expediente": fim_exp.strftime("%H:%M"),
        "minutos_ate_fim_expediente": minutos_ate_fim,
        "compromissos_restantes_hoje": compromissos_hoje,
        "tarefas_pendentes": tarefas,
        "ideias_recentes": ideias,
        "janela_minutos_estimada": minutos_ate_fim,
    }


# --- Memória permanente ---


def salvar_memoria(categoria: str, fato: str) -> int:
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO memoria_permanente (categoria, fato, criado_em)
            VALUES (?, ?, ?)
            """,
            (categoria.strip(), fato.strip(), _agora_str()),
        )
        return int(cur.lastrowid)


def listar_memoria_permanente() -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, categoria, fato FROM memoria_permanente
            ORDER BY categoria ASC, id ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def bloco_memoria_system() -> str:
    itens = listar_memoria_permanente()
    if not itens:
        return "MEMÓRIA PERMANENTE: (vazio)"
    linhas = [f"- [{i['categoria']}] {i['fato']}" for i in itens]
    return "MEMÓRIA PERMANENTE (fatos fixos do usuário):\n" + "\n".join(linhas)


# --- Histórico chat ---


def salvar_mensagem_historico(chat_id: int, role: str, content: str) -> None:
    with _conn() as conn:
        conn.execute(
            """
            INSERT INTO historico_chat (chat_id, role, content, criado_em)
            VALUES (?, ?, ?, ?)
            """,
            (chat_id, role, content, _agora_str()),
        )


def carregar_historico(chat_id: int, limit: int = 40) -> list[dict[str, str]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT role, content FROM historico_chat
            WHERE chat_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (chat_id, limit),
        ).fetchall()
    rows = list(reversed(rows))
    return [{"role": str(r["role"]), "content": str(r["content"])} for r in rows]


def limpar_historico(chat_id: int) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM historico_chat WHERE chat_id = ?", (chat_id,))


# --- Rotinas fixas ---

_DIA_COD: dict[str, int] = {
    "seg": 0,
    "ter": 1,
    "qua": 2,
    "qui": 3,
    "sex": 4,
    "sab": 5,
    "dom": 6,
}


def _parse_hora_hhmm(horario: str) -> tuple[int, int]:
    h, m = horario.strip().split(":")
    return int(h), int(m)


def cadastrar_rotina(
    titulo: str,
    horario: str,
    dias_semana: str,
    antecedencia_min: int = 10,
) -> int:
    _parse_hora_hhmm(horario)
    dias = dias_semana.lower().replace(" ", "")
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO rotinas (titulo, horario, dias_semana, antecedencia_min, ultimo_aviso_data)
            VALUES (?, ?, ?, ?, NULL)
            """,
            (titulo.strip(), horario.strip(), dias, int(antecedencia_min)),
        )
        return int(cur.lastrowid)


def listar_rotinas() -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, titulo, horario, dias_semana, antecedencia_min, ultimo_aviso_data FROM rotinas"
        ).fetchall()
    return [dict(r) for r in rows]


def marcar_rotina_aviso(rotina_id: int, data: str) -> None:
    with _conn() as conn:
        conn.execute(
            "UPDATE rotinas SET ultimo_aviso_data = ? WHERE id = ?",
            (data, rotina_id),
        )


def rotinas_para_alerta() -> list[dict[str, Any]]:
    agora = agora_local().replace(second=0, microsecond=0)
    hoje = agora.strftime("%Y-%m-%d")
    dow = agora.weekday()
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, titulo, horario, dias_semana, antecedencia_min, ultimo_aviso_data FROM rotinas"
        ).fetchall()
    alertas: list[dict[str, Any]] = []
    for row in rows:
        dias = {d.strip() for d in str(row["dias_semana"]).split(",") if d.strip()}
        if not any(_DIA_COD.get(d) == dow for d in dias):
            continue
        if row["ultimo_aviso_data"] == hoje:
            continue
        hh, mm = _parse_hora_hhmm(str(row["horario"]))
        alvo = agora.replace(hour=hh, minute=mm, second=0, microsecond=0)
        inicio = alvo - timedelta(minutes=int(row["antecedencia_min"]))
        fim = alvo + timedelta(minutes=2)
        if inicio <= agora <= fim:
            alertas.append(dict(row))
    return alertas