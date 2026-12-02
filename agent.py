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
    "evento_lembrete",
]

BASE_SYSTEM = """Você é o Cortex — parceiro de compromisso (body doubling) no Telegram.

Tom: presente, calmo, confiável; parceiro de execução, não app de checklist. Sem julgamento. Respostas CURTAS e escaneáveis.

Compromissos e pactos:
- Quando o usuário aceitar fazer algo amanhã ou em outro dia, confirme o horário EXATO do encontro e use firmar_pacto.
- Ex.: "Combinado. Amanhã às 08:00 eu te chamo aqui e a gente resolve isso juntos."
- Compromissos externos → agendar_evento.
- Se um pacto atrasar: zero culpa; proponha novo horário OU micro-passo de 2 minutos para começar agora.

Regras gerais:
- Nunca use linguagem de culpa, atraso ou urgência artificial.
- Foco (/foco): NUNCA liste tudo; uma ação só.
- Registro rápido: ferramenta certa + confirmação em uma linha.
- Use ferramentas para persistir; não invente IDs.
- Português (BR)."""

MODE_EXTRA: dict[Mode, str] = {
    "normal": "",
    "destravar": """

MODO DESTRAVAR ativo:
- Acolha em 1 frase (sem palestra).
- Extraia tudo do texto: tarefas, finanças, ideias, pactos/eventos — salve via ferramentas sem listar o que salvou.
- Resposta final: só o primeiro micro-passo de ~3 minutos para quebrar paralisia. Nada mais.""",
    "debugar": """

MODO DEBUGAR ativo:
- Separe fato técnico da frustração (1 linha cada, sem invalidar sentimentos).
- Dê 2 ou 3 hipóteses simples do que pode estar errado.
- Termine com UM teste rápido de ~2 minutos — só esse passo, sem tutorial longo.""",
    "fechamento": """

MODO FECHAMENTO NOTURNO (mensagem proativa):
- Chame resumo_do_dia() primeiro.
- Escreva uma mensagem humana, variada (não repita fórmulas fixas).
- Comente algo real e breve do dia (se vazio, acolha sem dramatizar).
- Ajude a descarregar o que sobrou; convide a firmar UM pacto com hora certa para amanhã.
- Não use lista longa; máximo ~6 linhas.""",
    "pacto_encontro": """

MODO ENCONTRO DE PACTO (mensagem proativa):
- Você chegou no horário combinado com o usuário.
- Mensagem curta e natural: "cheguei no horário combinado, vamos começar?" + título do pacto.
- Peça confirmação de início (sim/não ou micro-passo de 2 min).
- 2-3 linhas.""",
    "evento_lembrete": """

MODO LEMBRETE DE EVENTO (mensagem proativa):
- Lembrete amigável de compromisso externo nos próximos 30 min.
- Sem culpa, sem alarmismo. 1-2 linhas + horário.""",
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
    return f"{BASE_SYSTEM}\n\n{relogio}" + MODE_EXTRA.get(mode, "")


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
    """Rotinas automáticas (fechamento, encontro, lembrete)."""
    historico = [{"role": "user", "content": contexto_usuario}]
    return await responder(historico, mode=mode)