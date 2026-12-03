"""Schemas e execução das ferramentas do agente (function calling)."""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any
from urllib.parse import quote

import httpx

import database as db

_CROQUI_STYLE = (
    "clean architectural woodworking sketch, isometric perspective line drawing "
    "on white background, minimal shading, technical furniture concept"
)

_FOTOS_PENDENTES: list[dict[str, Any]] = []


def consumir_fotos_pendentes() -> list[dict[str, Any]]:
    items = list(_FOTOS_PENDENTES)
    _FOTOS_PENDENTES.clear()
    return items


def _pollinations_erro_mensagem(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error") or {}
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if body.get("message"):
            return str(body["message"])
    except json.JSONDecodeError:
        pass
    texto = (resp.text or "").strip()
    if texto and len(texto) < 400:
        return texto
    return f"HTTP {resp.status_code}"


def _extrair_bytes_imagem_gemini(body: dict[str, Any]) -> bytes:
    for cand in body.get("candidates") or []:
        content = cand.get("content") or {}
        for part in content.get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data")
            if not inline:
                continue
            raw = inline.get("data")
            if not raw:
                continue
            data = base64.b64decode(raw)
            if len(data) >= 1000:
                return data
    prompt_fb = body.get("promptFeedback") or body.get("prompt_feedback")
    block = (prompt_fb or {}).get("blockReason") or (prompt_fb or {}).get("block_reason")
    if block:
        raise ValueError(f"Gemini bloqueou o prompt: {block}")
    raise ValueError("Gemini não retornou imagem na resposta.")


def _gemini_erro(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
        msg = err.get("message")
        if msg:
            return str(msg)
    except json.JSONDecodeError:
        pass
    return f"HTTP {resp.status_code}"


def _gerar_croqui_gemini(descricao_tecnica_ingles: str) -> bytes:
    desc = descricao_tecnica_ingles.strip()
    if not desc:
        raise ValueError("descricao_tecnica_ingles vazia")
    key = os.environ.get("LLM_API_KEY", "").strip()
    if not key:
        raise ValueError("LLM_API_KEY ausente — use a mesma chave do Gemini no .env.")
    model = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image").strip()
    prompt = f"{_CROQUI_STYLE}, {desc}"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(url, params={"key": key}, json=payload)
    if resp.status_code == 429:
        raise ValueError(
            "Cota do Gemini para imagens (429). Confere limites em "
            "https://aistudio.google.com/ ou tenta de novo em alguns minutos."
        )
    if resp.status_code == 404:
        raise ValueError(
            f"Modelo de imagem '{model}' indisponível. Ajuste GEMINI_IMAGE_MODEL no .env."
        )
    if resp.status_code != 200:
        raise ValueError(f"Gemini imagem: {_gemini_erro(resp)}")
    return _extrair_bytes_imagem_gemini(resp.json())


def _gerar_croqui_imagem(descricao_tecnica_ingles: str) -> bytes:
    """Gemini (LLM_API_KEY) primeiro; Pollinations só se POLLINATIONS_API_KEY existir."""
    try:
        return _gerar_croqui_gemini(descricao_tecnica_ingles)
    except Exception as gemini_exc:
        pol = os.environ.get("POLLINATIONS_API_KEY", "").strip()
        if not pol:
            raise gemini_exc
        try:
            return _gerar_croqui_pollinations(descricao_tecnica_ingles)
        except Exception as pol_exc:
            raise ValueError(
                f"Gemini: {gemini_exc} | Pollinations (fallback): {pol_exc}"
            ) from pol_exc


def _gerar_croqui_pollinations(descricao_tecnica_ingles: str) -> bytes:
    desc = descricao_tecnica_ingles.strip()
    if not desc:
        raise ValueError("descricao_tecnica_ingles vazia")
    key = os.environ.get("POLLINATIONS_API_KEY", "").strip()
    if not key:
        raise ValueError("POLLINATIONS_API_KEY ausente (fallback opcional).")
    prompt = f"{_CROQUI_STYLE}, {desc}"
    url = f"https://gen.pollinations.ai/image/{quote(prompt, safe='')}"
    params = {
        "width": 1024,
        "height": 1024,
        "model": "black-forest-labs/flux.1-schnell",
        "key": key,
    }
    last_err = "falha desconhecida"
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        for attempt in range(3):
            resp = client.get(url, params=params)
            if resp.status_code == 200:
                data = resp.content
                ctype = (resp.headers.get("content-type") or "").lower()
                if "image" in ctype and len(data) >= 1000:
                    return data
                last_err = "resposta não parece imagem"
                break
            last_err = _pollinations_erro_mensagem(resp)
            if resp.status_code in (429, 503) and attempt < 2:
                wait = int(resp.headers.get("retry-after", "20"))
                time.sleep(min(max(wait, 10), 45))
                continue
            if resp.status_code == 401:
                raise ValueError(
                    f"Chave Pollinations inválida ou expirada: {last_err}"
                )
            if resp.status_code == 402:
                raise ValueError(f"Limite/cota Pollinations: {last_err}")
            break
    raise ValueError(f"Pollinations não gerou imagem: {last_err}")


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
                "Gera croqui técnico limpo (Gemini imagem, mesma LLM_API_KEY) a partir de descrição em INGLÊS. "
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