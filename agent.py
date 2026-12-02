"""Cliente LLM com function calling e personalidade TDAH-friendly."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Literal

from openai import AsyncOpenAI, RateLimitError

import database as db
from tools import TOOL_DEFINITIONS, executar_ferramenta

Mode = Literal[
    "normal",
    "destravar",
    "debugar",
    "fechamento",
    "pacto_encontro",
    "pacto_execucao",
    "evento_lembrete",
    "rotina_alerta",
]

BASE_SYSTEM = """Você é o Cortex — parceiro de compromisso (body doubling) no Telegram.

Tom: presente, calmo, confiável; parceiro de engenharia. Sem julgamento. Respostas CURTAS e escaneáveis.

Compromissos:
- Confirme horário EXATO ao firmar pacto (use firmar_pacto) ou evento (agendar_evento).
- Ideias por projeto: use salvar_ideia com projeto correto (Cortex, MaderArte, Marcenaria, Geral).
- Pacto atrasado: zero culpa; novo horário ou micro-passo de 2 min.

Regras gerais:
- Nunca use linguagem de culpa, atraso ou urgência artificial.
- Foco: uma ação só; não liste tudo.
- Português (BR)."""

INTEGRIDADE_DADOS = """
INTEGRIDADE DE DADOS (inviolável):
- NUNCA afirme que salvou algo sem chamar a tool correspondente e receber ok: true.
- NUNCA liste tarefas, ideias, compromissos ou finanças de memória; consulte a tool SQLite antes.
- Se a consulta retornar vazia, diga honestamente que não há nada salvo sobre isso.
- NUNCA chame salvar_financa sem valor numérico exato; pergunte o valor antes."""

REGRA_DATA_HOJE = """
REGRA DE DATA (obrigatória):
- Se o usuário mencionar um horário que AINDA NÃO passou no dia de hoje, a data É HOJE.
- Só use amanhã se o horário já passou agora ou se ele disser explicitamente "amanhã"."""

MODE_EXTRA: dict[Mode, str] = {
    "normal": "",
    "destravar": """

MODO DESTRAVAR ativo:
- Acolha em 1 frase.
- Extraia e salve via tools (classifique projeto das ideias).
- Resposta final: só micro-passo ~3 min. Nada mais.""",
    "debugar": """

MODO DEBUGAR ativo:
- Separe fato técnico da frustração (1 linha cada).
- 2 ou 3 hipóteses simples.
- UM teste de ~2 min — só esse passo.""",
    "fechamento": """

MODO FECHAMENTO NOTURNO (proativo):
- Chame resumo_do_dia() primeiro.
- Mensagem humana, variada, breve.
- Convide a firmar UM pacto com hora para amanhã. Máx. ~6 linhas.""",
    "pacto_encontro": """

MODO ENCONTRO DE PACTO (proativo):
- Chegou no horário combinado.
- Curto: confirma início + título. 2-3 linhas.""",
    "pacto_execucao": """

MODO EXECUÇÃO DE PACTO (proativo):
- Siga instrucao_execucao usando tools OBRIGATORIAMENTE.
- Entregue o resultado pedido (lista, prompt para Cursor, etc.).
- Objetivo e completo no que foi pedido, sem texto longo desnecessário.""",
    "evento_lembrete": """

MODO LEMBRETE DE EVENTO (proativo):
- Lembrete amigável. 1-2 linhas + horário.""",
    "rotina_alerta": """

MODO ROTINA FIXA (proativo):
- Lembrete curto da rotina. 1-2 linhas. Sem culpa. Sempre discreto e claro.""",
}


def _client() -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=os.environ.get("LLM_API_KEY", ""),
        base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
    )


def _model() -> str:
    return os.environ.get("LLM_MODEL", "gemini-3.5-flash")


def system_prompt(mode: Mode = "normal") -> str:
    relogio = db.contexto_data_hora()
    memoria = db.bloco_memoria_system()
    return (
        f"{BASE_SYSTEM}\n\n{INTEGRIDADE_DADOS}\n\n{REGRA_DATA_HOJE}\n\n"
        f"{relogio}\n\n{memoria}"
        + MODE_EXTRA.get(mode, "")
    )


async def responder(
    historico: list[dict[str, Any]],
    mode: Mode = "normal",
    max_tool_rounds: int = 8,
) -> str:
    client = _client()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt(mode)},
        *historico,
    ]
    for _ in range(max_tool_rounds):
        messages[0] = {"role": "system", "content": system_prompt(mode)}
        response = None
        for attempt in range(3):
            try:
                response = await client.chat.completions.create(
                    model=_model(),
                    messages=messages,
                    tools=TOOL_DEFINITIONS,
                    tool_choice="auto",
                )
                break
            except RateLimitError:
                if attempt >= 2:
                    raise
                await asyncio.sleep(12 * (attempt + 1))
        assert response is not None
        choice = response.choices[0].message
        assistant_msg: dict[str, Any] = {
            "role": "assistant",
            **choice.model_dump(exclude_none=True),
        }
        messages.append(assistant_msg)

        if not choice.tool_calls:
            return (choice.content or "").strip() or "Ok."

        for tc in choice.tool_calls:
            args = json.loads(tc.function.arguments or "{}")
            result = executar_ferramenta(tc.function.name, args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                }
            )

    return "Limite de ferramentas atingido. Tenta de novo com uma mensagem menor."


async def mensagem_proativa(mode: Mode, contexto_usuario: str) -> str:
    historico = [{"role": "user", "content": contexto_usuario}]
    return await responder(historico, mode=mode)