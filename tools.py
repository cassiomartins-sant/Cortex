"""Schemas e execução das ferramentas do agente (function calling)."""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx

import database as db

_CROQUI_STYLE = (
    "clean architectural woodworking sketch, isometric perspective line drawing "
    "on white background, minimal shading, technical furniture concept"
)

_HF_FLUX_URL = (
    "https://router.huggingface.co/hf-inference/models/"
    "black-forest-labs/FLUX.1-schnell"
)

_FOTOS_PENDENTES: list[dict[str, Any]] = []


def consumir_fotos_pendentes() -> list[dict[str, Any]]:
    items = list(_FOTOS_PENDENTES)
    _FOTOS_PENDENTES.clear()
    return items


def _hf_erro(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])
    except json.JSONDecodeError:
        pass
    texto = (resp.text or "").strip()
    if texto and len(texto) < 400:
        return texto
    return f"HTTP {resp.status_code}"


def _bytes_parecem_imagem(data: bytes, content_type: str) -> bool:
    if len(data) < 1000:
        return False
    ctype = content_type.lower()
    if "image" in ctype:
        return True
    return data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8\xff")


def _gerar_croqui_imagem(descricao_tecnica_ingles: str) -> bytes:
    desc = descricao_tecnica_ingles.strip()
    if not desc:
        raise ValueError("descricao_tecnica_ingles vazia")
    token = os.environ.get("HF_API_TOKEN", "").strip()
    if not token:
        raise ValueError(
            "HF_API_TOKEN ausente no .env. Token gratuito com permissão de leitura: "
            "https://huggingface.co/settings/tokens"
        )
    prompt_final = f"{_CROQUI_STYLE}, {desc}"
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"inputs": prompt_final}
    last_err = "falha desconhecida"
    with httpx.Client(timeout=180.0) as client:
        for attempt in range(4):
            resp = client.post(_HF_FLUX_URL, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.content
                if _bytes_parecem_imagem(data, resp.headers.get("content-type") or ""):
                    return data
                last_err = "resposta não parece imagem"
                break
            last_err = _hf_erro(resp)
            if resp.status_code in (429, 503) and attempt < 3:
                wait = 20 * (attempt + 1)
                retry_after = resp.headers.get("retry-after")
                if retry_after and retry_after.isdigit():
                    wait = min(int(retry_after), 60)
                time.sleep(wait)
                continue
            if resp.status_code == 401:
                raise ValueError(f"HF_API_TOKEN inválido: {last_err}")
            break
    raise ValueError(f"Hugging Face (FLUX.1-schnell): {last_err}")


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "salvar_tarefa",
            "description": "Registra tarefa pendente com metadados opcionais.",
            "parameters": {
                "type": "object",
                "properties": {
                    "descricao": {"type": "string"},
                    "prioridade": {"type": "string", "enum": ["baixa", "media", "alta"]},
                    "dificuldade": {"type": "string", "enum": ["baixa", "media", "alta"]},
                    "tempo_estimado_min": {"type": "integer"},
                },
                "required": ["descricao"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "concluir_tarefa",
            "description": "Marca uma tarefa como concluída pelo id.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tarefa_id": {"type": "integer", "description": "ID da tarefa."}
                },
                "required": ["tarefa_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_tarefas_pendentes",
            "description": "Lista tarefas pendentes no banco (consulta obrigatória antes de afirmar).",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo de itens (padrão 20)."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "salvar_financa",
            "description": "Registra entrada ou saída. Exige valor numérico exato.",
            "parameters": {
                "type": "object",
                "properties": {
                    "descricao": {"type": "string"},
                    "valor": {"type": "number"},
                    "tipo": {"type": "string", "enum": ["entrada", "saida"]},
                    "categoria": {"type": "string", "description": "Opcional."},
                },
                "required": ["descricao", "valor", "tipo"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "salvar_ideia",
            "description": "Guarda ideia no backlog do projeto com metadados opcionais.",
            "parameters": {
                "type": "object",
                "properties": {
                    "conteudo": {"type": "string"},
                    "projeto": {
                        "type": "string",
                        "description": "Nome livre do projeto; padrão Geral se omitido.",
                    },
                    "prioridade": {"type": "string", "enum": ["baixa", "media", "alta"]},
                    "dificuldade": {"type": "string", "enum": ["baixa", "media", "alta"]},
                    "tempo_estimado_min": {"type": "integer"},
                },
                "required": ["conteudo"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_financas_recentes",
            "description": "Consulta finanças no banco.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo (padrão 5)."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_ideias_recentes",
            "description": "Consulta ideias; filtre por projeto quando relevante.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo (padrão 5)."},
                    "projeto": {
                        "type": "string",
                        "description": "Opcional: filtrar por nome do projeto.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "firmar_pacto",
            "description": "Encontro com hora entre usuário e Cortex. data_hora = YYYY-MM-DD HH:MM local.",
            "parameters": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "data_hora": {"type": "string"},
                    "instrucao_execucao": {
                        "type": "string",
                        "description": "Opcional: o que executar no horário (tools a usar).",
                    },
                },
                "required": ["titulo", "data_hora"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "agendar_evento",
            "description": "Compromisso externo com data_hora YYYY-MM-DD HH:MM.",
            "parameters": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "data_hora": {"type": "string"},
                    "instrucao_execucao": {"type": "string", "description": "Opcional."},
                },
                "required": ["titulo", "data_hora"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_compromissos_proximos",
            "description": "Consulta pactos e eventos futuros.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Máximo (padrão 15)."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "concluir_compromisso",
            "description": "Marca pacto ou evento como concluído.",
            "parameters": {
                "type": "object",
                "properties": {"compromisso_id": {"type": "integer"}},
                "required": ["compromisso_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "resumo_do_dia",
            "description": "Resumo estruturado do dia (consulta banco).",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cadastrar_rotina",
            "description": "Rotina recorrente; dias_semana ex: seg,ter,qua,qui,sex.",
            "parameters": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "horario": {"type": "string", "description": "HH:MM"},
                    "dias_semana": {"type": "string"},
                    "antecedencia_min": {"type": "integer", "description": "Padrão 10."},
                },
                "required": ["titulo", "horario", "dias_semana"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_rotinas",
            "description": "Lista rotinas cadastradas.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "listar_regras",
            "description": "Lista regras de comportamento aprendidas (ativas e inativas).",
            "parameters": {
                "type": "object",
                "properties": {
                    "apenas_ativas": {"type": "boolean", "description": "Padrão true."}
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "adicionar_regra",
            "description": (
                "Salva regra aprendida. Só após confirmação explícita 'sim' do usuário "
                "na mensagem seguinte à proposta exibida no chat."
            ),
            "parameters": {
                "type": "object",
                "properties": {"regra": {"type": "string"}},
                "required": ["regra"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "desativar_regra",
            "description": (
                "Desativa regra por id. Só após confirmação explícita 'sim' do usuário "
                "depois de mostrar o texto exato da regra no chat."
            ),
            "parameters": {
                "type": "object",
                "properties": {"regra_id": {"type": "integer"}},
                "required": ["regra_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analisar_tempo_livre",
            "description": (
                "Analisa janela até fim do expediente, compromissos de hoje, "
                "tarefas e ideias com tempo/dificuldade."
            ),
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "gerar_croqui",
            "description": (
                "Gera croqui técnico limpo (Hugging Face FLUX.1-schnell) a partir de descrição em INGLÊS. "
                "A imagem é enviada ao usuário no Telegram."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "descricao_tecnica_ingles": {
                        "type": "string",
                        "description": "Estrutura do móvel em inglês (portas, gavetas, nichos, proporções).",
                    }
                },
                "required": ["descricao_tecnica_ingles"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "salvar_memoria",
            "description": "Fato permanente (rotinas, contexto pessoal, projetos ativos, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "categoria": {"type": "string"},
                    "fato": {"type": "string"},
                },
                "required": ["categoria", "fato"],
            },
        },
    },
]


def executar_ferramenta(nome: str, argumentos: dict[str, Any]) -> str:
    try:
        if nome == "salvar_tarefa":
            tid = db.add_tarefa(
                argumentos["descricao"],
                argumentos.get("prioridade", "media"),
                argumentos.get("dificuldade", "media"),
                argumentos.get("tempo_estimado_min"),
            )
            return json.dumps({"ok": True, "tarefa_id": tid}, ensure_ascii=False)
        if nome == "concluir_tarefa":
            ok = db.concluir_tarefa(int(argumentos["tarefa_id"]))
            return json.dumps({"ok": ok}, ensure_ascii=False)
        if nome == "listar_tarefas_pendentes":
            limit = int(argumentos.get("limit", 20))
            return json.dumps(db.listar_tarefas_pendentes(limit), ensure_ascii=False)
        if nome == "salvar_financa":
            if argumentos.get("valor") is None:
                return json.dumps(
                    {
                        "ok": False,
                        "erro": "valor numérico obrigatório — pergunte ao usuário antes de salvar.",
                    },
                    ensure_ascii=False,
                )
            fid = db.add_financa(
                argumentos["descricao"],
                float(argumentos["valor"]),
                argumentos["tipo"],
                argumentos.get("categoria"),
            )
            return json.dumps({"ok": True, "financa_id": fid}, ensure_ascii=False)
        if nome == "salvar_ideia":
            iid = db.add_ideia(
                argumentos["conteudo"],
                argumentos.get("projeto", "Geral"),
                argumentos.get("prioridade", "media"),
                argumentos.get("dificuldade", "media"),
                argumentos.get("tempo_estimado_min"),
            )
            return json.dumps({"ok": True, "ideia_id": iid}, ensure_ascii=False)
        if nome == "listar_financas_recentes":
            limit = int(argumentos.get("limit", 5))
            return json.dumps(db.listar_financas_recentes(limit), ensure_ascii=False)
        if nome == "listar_ideias_recentes":
            limit = int(argumentos.get("limit", 5))
            projeto = argumentos.get("projeto")
            return json.dumps(
                db.listar_ideias_recentes(limit, projeto),
                ensure_ascii=False,
            )
        if nome in ("firmar_pacto", "agendar_evento"):
            titulo = argumentos["titulo"]
            data_hora = argumentos["data_hora"]
            instr = argumentos.get("instrucao_execucao")
            try:
                canon = db.validar_compromisso_futuro(data_hora)
            except ValueError as exc:
                return json.dumps(
                    {
                        "ok": False,
                        "erro": str(exc),
                        "agora": db.contexto_data_hora(),
                    },
                    ensure_ascii=False,
                )
            if nome == "firmar_pacto":
                cid = db.firmar_pacto(titulo, canon, instr)
                return json.dumps({"ok": True, "compromisso_id": cid, "tipo": "pacto"}, ensure_ascii=False)
            cid = db.agendar_evento(titulo, canon, instr)
            return json.dumps({"ok": True, "compromisso_id": cid, "tipo": "evento"}, ensure_ascii=False)
        if nome == "listar_compromissos_proximos":
            limit = int(argumentos.get("limit", 15))
            return json.dumps(db.listar_compromissos_proximos(limit), ensure_ascii=False)
        if nome == "concluir_compromisso":
            ok = db.concluir_compromisso(int(argumentos["compromisso_id"]))
            return json.dumps({"ok": ok}, ensure_ascii=False)
        if nome == "resumo_do_dia":
            return json.dumps(db.resumo_do_dia(), ensure_ascii=False)
        if nome == "cadastrar_rotina":
            rid = db.cadastrar_rotina(
                argumentos["titulo"],
                argumentos["horario"],
                argumentos["dias_semana"],
                int(argumentos.get("antecedencia_min", 10)),
            )
            return json.dumps({"ok": True, "rotina_id": rid}, ensure_ascii=False)
        if nome == "listar_rotinas":
            return json.dumps(db.listar_rotinas(), ensure_ascii=False)
        if nome == "gerar_croqui":
            img = _gerar_croqui_imagem(argumentos["descricao_tecnica_ingles"])
            _FOTOS_PENDENTES.append(
                {"data": img, "caption": "Croqui técnico — marcenaria"}
            )
            return json.dumps(
                {"ok": True, "mensagem": "Croqui gerado e enviado ao chat."},
                ensure_ascii=False,
            )
        if nome == "salvar_memoria":
            mid = db.salvar_memoria(argumentos["categoria"], argumentos["fato"])
            return json.dumps({"ok": True, "memoria_id": mid}, ensure_ascii=False)
        if nome == "listar_regras":
            ativas = argumentos.get("apenas_ativas", True)
            return json.dumps(db.listar_regras(apenas_ativas=bool(ativas)), ensure_ascii=False)
        if nome == "adicionar_regra":
            texto = argumentos["regra"].strip()
            if not db.regra_confirmacao_liberada():
                db.registrar_pendente_regra("adicionar", texto)
                return json.dumps(
                    {
                        "ok": False,
                        "codigo": "CONFIRMACAO_NECESSARIA",
                        "regra_proposta": texto,
                        "mensagem": (
                            "Mostre esta regra ao usuário no chat e aguarde 'sim' "
                            "na próxima mensagem antes de tentar salvar de novo."
                        ),
                    },
                    ensure_ascii=False,
                )
            rid = db.adicionar_regra(texto)
            db.consumir_confirmacao_regra()
            db.limpar_pendente_regra()
            return json.dumps({"ok": True, "regra_id": rid}, ensure_ascii=False)
        if nome == "desativar_regra":
            rid = int(argumentos["regra_id"])
            reg = db.obter_regra(rid)
            if not reg:
                return json.dumps({"ok": False, "erro": "regra não encontrada"}, ensure_ascii=False)
            if not db.regra_confirmacao_liberada():
                db.registrar_pendente_regra("desativar", reg["regra"], rid)
                return json.dumps(
                    {
                        "ok": False,
                        "codigo": "CONFIRMACAO_NECESSARIA",
                        "regra_id": rid,
                        "regra_proposta": reg["regra"],
                        "mensagem": "Mostre o texto exato ao usuário e aguarde 'sim' para desativar.",
                    },
                    ensure_ascii=False,
                )
            ok = db.desativar_regra(rid)
            db.consumir_confirmacao_regra()
            db.limpar_pendente_regra()
            return json.dumps({"ok": ok}, ensure_ascii=False)
        if nome == "analisar_tempo_livre":
            return json.dumps(db.analisar_tempo_livre(), ensure_ascii=False)
        return json.dumps({"ok": False, "erro": f"ferramenta desconhecida: {nome}"})
    except Exception as e:
        return json.dumps({"ok": False, "erro": str(e)}, ensure_ascii=False)