"""Schemas e execução das ferramentas do agente (function calling)."""

from __future__ import annotations

import base64
import json
import os
import time
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx

import database as db

_ROOT = Path(__file__).resolve().parent
_DOTENV_LOADED = False


def _load_dotenv_once() -> None:
    global _DOTENV_LOADED
    if _DOTENV_LOADED:
        return
    env_path = _ROOT / ".env"
    if env_path.is_file():
        try:
            from dotenv import load_dotenv

            load_dotenv(env_path, override=False)
        except ImportError:
            pass
    _DOTENV_LOADED = True

_CROQUI_STYLE = (
    "clean architectural woodworking sketch, isometric perspective line drawing "
    "on white background, minimal shading, technical furniture concept"
)

_HF_FLUX_MODEL = "black-forest-labs/FLUX.1-schnell"
_HF_FLUX_PROVIDERS = ("fal-ai", "hf-inference", "together")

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


def _hf_api_token() -> str:
    _load_dotenv_once()
    for var in (
        "HF_API_TOKEN",
        "HF_TOKEN",
        "HUGGINGFACE_API_TOKEN",
        "HUGGING_FACE_API_KEY",
    ):
        val = os.environ.get(var, "").strip()
        if val:
            return val
    return ""


def croqui_imagem_configurado() -> bool:
    return bool(_hf_api_token())


def _bytes_parecem_imagem(data: bytes, content_type: str) -> bool:
    if len(data) < 1000:
        return False
    ctype = content_type.lower()
    if "image" in ctype:
        return True
    return data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8")


def _extrair_imagem_hf(resp: httpx.Response) -> bytes:
    ctype = resp.headers.get("content-type") or ""
    data = resp.content
    if _bytes_parecem_imagem(data, ctype):
        return data
    if "json" in ctype.lower() or (data and data[:1] == b"{"):
        body = resp.json()
        if isinstance(body, dict):
            err = body.get("error")
            if err:
                raise ValueError(str(err))
            for key in ("image", "data", "output"):
                val = body.get(key)
                if isinstance(val, str) and len(val) > 100:
                    decoded = base64.b64decode(val)
                    if _bytes_parecem_imagem(decoded, "image/png"):
                        return decoded
    raise ValueError("resposta Hugging Face não contém imagem (verifique token Inference Providers).")


def _hf_providers() -> tuple[str, ...]:
    raw = os.environ.get("HF_INFERENCE_PROVIDER", "").strip()
    if raw:
        return (raw,)
    return _HF_FLUX_PROVIDERS


def _gerar_croqui_hf_sdk(prompt_final: str, token: str) -> bytes:
    from huggingface_hub import InferenceClient

    erros: list[str] = []
    for provider in _hf_providers():
        try:
            client = InferenceClient(provider=provider, api_key=token)
            image = client.text_to_image(
                prompt_final,
                model=_HF_FLUX_MODEL,
                width=1024,
                height=1024,
            )
            buf = BytesIO()
            image.save(buf, format="PNG")
            data = buf.getvalue()
            if _bytes_parecem_imagem(data, "image/png"):
                return data
            erros.append(f"{provider}: imagem vazia")
        except Exception as exc:
            erros.append(f"{provider}: {exc}")
    raise ValueError(" | ".join(erros[-3:]) if erros else "SDK HF falhou")


def _gerar_croqui_hf_http(prompt_final: str, token: str) -> bytes:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "image/png",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "inputs": prompt_final,
        "parameters": {"width": 1024, "height": 1024, "num_inference_steps": 8},
    }
    erros: list[str] = []
    with httpx.Client(timeout=180.0) as client:
        for provider in _hf_providers():
            url = (
                f"https://router.huggingface.co/{provider}/models/"
                f"{_HF_FLUX_MODEL}"
            )
            for attempt in range(3):
                resp = client.post(url, headers=headers, json=payload)
                if resp.status_code == 200:
                    try:
                        return _extrair_imagem_hf(resp)
                    except ValueError as exc:
                        erros.append(f"{provider}: {exc}")
                        break
                msg = _hf_erro(resp)
                if resp.status_code == 401:
                    raise ValueError(
                        f"Token Hugging Face inválido ou sem Inference Providers: {msg}"
                    )
                if resp.status_code in (429, 503) and attempt < 2:
                    wait = 20 * (attempt + 1)
                    retry_after = resp.headers.get("retry-after")
                    if retry_after and retry_after.isdigit():
                        wait = min(int(retry_after), 60)
                    time.sleep(wait)
                    continue
                erros.append(f"{provider}: HTTP {resp.status_code} — {msg}")
                break
    raise ValueError(" | ".join(erros[-3:]) if erros else "HTTP HF falhou")


def _gerar_croqui_imagem(descricao_tecnica_ingles: str) -> bytes:
    desc = descricao_tecnica_ingles.strip()
    if not desc:
        raise ValueError("descricao_tecnica_ingles vazia")
    token = _hf_api_token()
    if not token:
        raise ValueError(
            "HF_API_TOKEN ausente no .env (VPS e PC). Token fine-grained em "
            "https://huggingface.co/settings/tokens com Inference Providers."
        )
    prompt_final = f"{_CROQUI_STYLE}, {desc}"
    try:
        return _gerar_croqui_hf_sdk(prompt_final, token)
    except Exception as sdk_exc:
        try:
            return _gerar_croqui_hf_http(prompt_final, token)
        except Exception as http_exc:
            raise ValueError(f"SDK: {sdk_exc} | HTTP: {http_exc}") from http_exc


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