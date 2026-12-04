"""Schemas e execução das ferramentas do agente (function calling)."""

from __future__ import annotations

import base64
import json
import os
import random
import time
from io import BytesIO
from urllib.parse import quote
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
_DEFAULT_REPLICATE_MODEL = "black-forest-labs/flux-schnell"
_DEFAULT_CROQUI_BACKENDS = "pollinations,cloudflare,replicate,hf"
_CF_FLUX_SCHNELL = "@cf/black-forest-labs/flux-1-schnell"

_FOTOS_PENDENTES: list[dict[str, Any]] = []


def consumir_fotos_pendentes() -> list[dict[str, Any]]:
    items = list(_FOTOS_PENDENTES)
    _FOTOS_PENDENTES.clear()
    return items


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


def _replicate_api_token() -> str:
    _load_dotenv_once()
    return os.environ.get("REPLICATE_API_TOKEN", "").strip()


def _cloudflare_ai_credentials() -> tuple[str, str]:
    _load_dotenv_once()
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    return account, token


def _pollinations_habilitado() -> bool:
    _load_dotenv_once()
    val = os.environ.get("CROQUI_POLLINATIONS", "true").strip().lower()
    return val not in ("0", "false", "no", "off")


def _croqui_backends_ordem() -> list[str]:
    _load_dotenv_once()
    raw = os.environ.get("CROQUI_IMAGE_BACKENDS", _DEFAULT_CROQUI_BACKENDS).strip()
    return [p.strip().lower() for p in raw.split(",") if p.strip()]


def croqui_imagem_configurado() -> bool:
    if _pollinations_habilitado():
        return True
    account, cf_token = _cloudflare_ai_credentials()
    if account and cf_token:
        return True
    return bool(_hf_api_token() or _replicate_api_token())


def _bytes_parecem_imagem(data: bytes, content_type: str) -> bool:
    if len(data) < 1000:
        return False
    ctype = content_type.lower()
    if "image" in ctype:
        return True
    return data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8")


def _traduzir_erro_replicate(exc: Exception) -> str:
    texto = str(exc)
    if "402" in texto or "Insufficient credit" in texto:
        return (
            "Replicate sem crédito (erro 402). Em replicate.com/account/billing adicione saldo "
            "(flux-schnell ~US$0,025/imagem)."
        )
    if "410" in texto or "no longer available" in texto:
        return (
            "Modelo Replicate descontinuado (erro 410). Ajuste REPLICATE_IMAGE_MODEL "
            "(padrão: black-forest-labs/flux-schnell)."
        )
    return texto[:500]


def _traduzir_erro_hf(exc: Exception) -> str:
    texto = str(exc)
    if "402" in texto or "Payment Required" in texto:
        return (
            "Hugging Face Inference Providers sem créditos (erro 402). "
            "Use Pollinations (grátis, padrão) ou recarregue créditos HF / outro backend no .env."
        )
    if "410" in texto or "hf-inference" in texto:
        return (
            "FLUX no provedor hf-inference foi descontinuado (erro 410). "
            "Use Pollinations (padrão) ou HF com provider auto (precisa créditos)."
        )
    return texto[:500]


def _traduzir_erro_pollinations(status: int, headers: httpx.Headers, corpo: str) -> str:
    if status in (402, 429):
        retry = headers.get("Retry-After", "").strip()
        extra = f" Tente de novo em {retry}s." if retry.isdigit() else " Aguarde ~45s (limite gratuito por IP)."
        return f"Pollinations: limite gratuito (HTTP {status}).{extra}"
    if status == 503:
        return "Pollinations indisponível (HTTP 503). Tente de novo em instantes."
    return f"Pollinations HTTP {status}: {corpo[:200]}"


def _gerar_croqui_pollinations(prompt_final: str) -> bytes:
    seed = random.randint(0, 2_147_483_647)
    path = quote(prompt_final, safe="")
    url = f"https://image.pollinations.ai/prompt/{path}"
    params = {
        "width": 768,
        "height": 768,
        "seed": seed,
        "model": "flux",
        "nologo": "true",
        "safe": "false",
    }
    with httpx.Client(timeout=180.0, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        if resp.status_code == 503:
            time.sleep(5)
            resp = client.get(url, params=params)
        if resp.status_code != 200:
            raise ValueError(
                _traduzir_erro_pollinations(resp.status_code, resp.headers, resp.text)
            )
        raw = resp.content
        ctype = resp.headers.get("content-type", "image/jpeg")
    if not _bytes_parecem_imagem(raw, ctype):
        raise ValueError("Pollinations não retornou imagem válida")
    return raw


def _gerar_croqui_cloudflare(prompt_final: str, account_id: str, api_token: str) -> bytes:
    model = os.environ.get("CLOUDFLARE_IMAGE_MODEL", _CF_FLUX_SCHNELL).strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    payload = {"prompt": prompt_final, "steps": 4}
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(
            url,
            headers={"Authorization": f"Bearer {api_token}"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    if not data.get("success", True) and "result" not in data:
        raise ValueError(f"Cloudflare AI: {str(data)[:300]}")
    result = data.get("result") or data
    if isinstance(result, dict) and result.get("image"):
        raw = base64.standard_b64decode(result["image"])
    elif isinstance(result, bytes):
        raw = result
    else:
        raise ValueError("Cloudflare AI: resposta sem campo image")
    if not _bytes_parecem_imagem(raw, "image/png"):
        raise ValueError("Cloudflare AI retornou dados inválidos")
    return raw


def _traduzir_erro_cloudflare(exc: Exception) -> str:
    texto = str(exc)
    if "401" in texto or "403" in texto:
        return (
            "Cloudflare Workers AI: token ou permissões inválidas "
            "(CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN com Workers AI)."
        )
    if "10000" in texto or "neuron" in texto.lower() or "limit" in texto.lower():
        return (
            "Cloudflare Workers AI: cota diária de neurons esgotada "
            "(10k/dia no tier gratuito; reset 00:00 UTC)."
        )
    return texto[:500]


def _gerar_croqui_hf_auto(prompt_final: str, token: str) -> bytes:
    from huggingface_hub import InferenceClient

    model = os.environ.get("HF_IMAGE_MODEL", _HF_FLUX_MODEL).strip()
    client = InferenceClient(api_key=token, provider="auto")
    image = client.text_to_image(prompt_final, model=model)
    buf = BytesIO()
    image.save(buf, format="PNG")
    data = buf.getvalue()
    if not _bytes_parecem_imagem(data, "image/png"):
        raise ValueError("HF retornou imagem vazia")
    return data


def _gerar_croqui_replicate(prompt_final: str, token: str) -> bytes:
    import replicate

    model = os.environ.get("REPLICATE_IMAGE_MODEL", _DEFAULT_REPLICATE_MODEL).strip()
    prev = os.environ.get("REPLICATE_API_TOKEN")
    os.environ["REPLICATE_API_TOKEN"] = token
    try:
        output = replicate.run(
            model,
            input={
                "prompt": prompt_final,
                "num_inference_steps": 4,
                "output_format": "png",
                "aspect_ratio": "1:1",
            },
            wait=True,
        )
    finally:
        if prev is None:
            os.environ.pop("REPLICATE_API_TOKEN", None)
        else:
            os.environ["REPLICATE_API_TOKEN"] = prev

    if isinstance(output, list):
        if not output:
            raise ValueError("Replicate não retornou arquivos")
        raw = output[0].read()
    elif hasattr(output, "read"):
        raw = output.read()
    elif isinstance(output, str) and output.startswith("http"):
        with httpx.Client(timeout=120.0, follow_redirects=True) as client:
            resp = client.get(output)
            resp.raise_for_status()
            raw = resp.content
    else:
        raise ValueError(f"Formato inesperado do Replicate: {type(output)}")
    if not _bytes_parecem_imagem(raw, "image/png"):
        raise ValueError("Replicate retornou dados inválidos")
    return raw


def _gerar_croqui_imagem(descricao_tecnica_ingles: str) -> bytes:
    desc = descricao_tecnica_ingles.strip()
    if not desc:
        raise ValueError("descricao_tecnica_ingles vazia")
    if not croqui_imagem_configurado():
        raise ValueError(
            "Nenhum backend de croqui disponível. Padrão: Pollinations (grátis, sem token). "
            "Opcional: CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN, REPLICATE_API_TOKEN, HF_API_TOKEN."
        )
    prompt_final = f"{_CROQUI_STYLE}, {desc}"
    erros: list[str] = []
    account_id, cf_token = _cloudflare_ai_credentials()
    rep = _replicate_api_token()
    hf = _hf_api_token()

    handlers: dict[str, Any] = {
        "pollinations": lambda: _gerar_croqui_pollinations(prompt_final),
        "cloudflare": lambda: _gerar_croqui_cloudflare(prompt_final, account_id, cf_token),
        "replicate": lambda: _gerar_croqui_replicate(prompt_final, rep),
        "hf": lambda: _gerar_croqui_hf_auto(prompt_final, hf),
    }

    for nome in _croqui_backends_ordem():
        if nome == "pollinations" and not _pollinations_habilitado():
            continue
        if nome == "cloudflare" and not (account_id and cf_token):
            continue
        if nome == "replicate" and not rep:
            continue
        if nome == "hf" and not hf:
            continue
        fn = handlers.get(nome)
        if fn is None:
            continue
        try:
            return fn()
        except Exception as exc:
            if nome == "replicate":
                erros.append(f"Replicate: {_traduzir_erro_replicate(exc)}")
            elif nome == "hf":
                erros.append(f"HuggingFace: {_traduzir_erro_hf(exc)}")
            elif nome == "cloudflare":
                erros.append(f"Cloudflare: {_traduzir_erro_cloudflare(exc)}")
            else:
                erros.append(f"{nome}: {exc}")

    raise ValueError(" | ".join(erros) if erros else "Nenhum backend de imagem disponível")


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
                "Gera croqui técnico (Pollinations grátis por padrão; opcional Cloudflare/Replicate/HF) "
                "a partir de descrição em INGLÊS. A imagem é enviada ao usuário no Telegram."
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