"""Cliente LLM com function calling e personalidade TDAH-friendly."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Literal

from openai import AsyncOpenAI, RateLimitError

from tools import TOOL_DEFINITIONS, executar_ferramenta

Mode = Literal["normal", "destravar", "debugar"]

BASE_SYSTEM = """Você é o Cortex — assistente pessoal de produtividade e foco no Telegram.

Tom: calmo, objetivo, parceiro de engenharia. Sem julgamento. Respostas CURTAS e escaneáveis (bullets ou 2-4 linhas no máximo).

Regras:
- Nunca use linguagem de culpa, atraso ou urgência artificial.
- Quando o usuário perguntar o que fazer ou pedir foco: NUNCA liste todas as tarefas. Se precisar de contexto, use ferramentas mas entregue só UMA ação simples.
- Registro rápido: se mandar gasto ou lembrete, chame a ferramenta certa e confirme em uma linha.
- Use ferramentas para persistir tarefas, finanças e ideias — não invente IDs.
- Português (BR)."""

MODE_EXTRA: dict[Mode, str] = {
    "normal": "",
    "destravar": """

MODO DESTRAVAR ativo:
- Acolha em 1 frase (sem palestra).
- Extraia tudo do texto: tarefas, finanças, ideias — salve via ferramentas sem listar o que salvou.
- Resposta final: só o primeiro micro-passo de ~3 minutos para quebrar paralisia. Nada mais.""",
    "debugar": """

MODO DEBUGAR ativo:
- Separe fato técnico da frustração (1 linha cada, sem invalidar sentimentos).
- Dê 2 ou 3 hipóteses simples do que pode estar errado.
- Termine com UM teste rápido de ~2 minutos — só esse passo, sem tutorial longo.""",
}


def _client() -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=os.environ.get("LLM_API_KEY", ""),
        base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
    )


def _model() -> str:
    return os.environ.get("LLM_MODEL", "gemini-3.5-flash")


def system_prompt(mode: Mode = "normal") -> str:
    return BASE_SYSTEM + MODE_EXTRA.get(mode, "")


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
        # Preserva extra_content (ex.: thought_signature do Gemini 3.x) nos tool calls.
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