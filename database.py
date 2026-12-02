"""SQLite simples — tarefas, finanças, ideias, compromissos."""

from __future__ import annotations

import os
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
                concluida_em TEXT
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
                data TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS compromissos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                titulo TEXT NOT NULL,
                data_hora TEXT NOT NULL,
                tipo TEXT NOT NULL CHECK (tipo IN ('pacto', 'evento')),
                avisado INTEGER NOT NULL DEFAULT 0,
                concluido INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        try:
            conn.execute("ALTER TABLE tarefas ADD COLUMN concluida_em TEXT")
        except sqlite3.OperationalError:
            pass


# --- Tarefas ---


def add_tarefa(descricao: str) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO tarefas (descricao, status, criada_em) VALUES (?, 'pendente', ?)",
            (descricao.strip(), _agora_str()),
        )
        return int(cur.lastrowid)


def listar_tarefas_pendentes(limit: int = 50) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, descricao, status, criada_em FROM tarefas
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


def add_ideia(conteudo: str) -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO ideias (conteudo, data) VALUES (?, ?)",
            (conteudo.strip(), _agora_str()),
        )
        return int(cur.lastrowid)


def listar_ideias_recentes(limit: int = 10) -> list[dict[str, Any]]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT id, conteudo, data FROM ideias ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


# --- Compromissos ---


def add_compromisso(titulo: str, data_hora: str, tipo: str) -> int:
    tipo = tipo.lower().strip()
    if tipo not in ("pacto", "evento"):
        raise ValueError("tipo deve ser 'pacto' ou 'evento'")
    dh = validar_compromisso_futuro(data_hora)
    with _conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO compromissos (titulo, data_hora, tipo, avisado, concluido)
            VALUES (?, ?, ?, 0, 0)
            """,
            (titulo.strip(), dh, tipo),
        )
        return int(cur.lastrowid)


def firmar_pacto(titulo: str, data_hora: str) -> int:
    return add_compromisso(titulo, data_hora, "pacto")


def agendar_evento(titulo: str, data_hora: str) -> int:
    return add_compromisso(titulo, data_hora, "evento")


def listar_compromissos_proximos(limit: int = 20) -> list[dict[str, Any]]:
    agora = agora_local().strftime("%Y-%m-%d %H:%M")
    with _conn() as conn:
        rows = conn.execute(
            """
            SELECT id, titulo, data_hora, tipo, avisado, concluido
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
            SELECT id, titulo, data_hora, tipo, avisado, concluido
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