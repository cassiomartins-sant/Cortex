"""Cliente LLM com function calling e personalidade TDAH-friendly."""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Literal

from openai import AsyncOpenAI, RateLimitError

import database as db
from tools import TOOL_DEFINITIONS, consumir_fotos_pendentes, executar_ferramenta

Mode = Literal[
    "normal",
    "captura_silenciosa",
    "tempo_livre",
    "destravar",
    "debugar",
    "fechamento",
    "pacto_encontro",
    "pacto_execucao",
    "evento_lembrete",
    "rotina_alerta",
]

# --- Constituição imutável (código; sem tool de edição) ---

CONSTITUICAO = """
CONSTITUIÇÃO IMUTÁVEL DO CORTEX:
1) Integridade de dados: nunca invente tarefas, finanças, ideias ou compromissos; consulte tools.
2) Transparência técnica: seja direto sobre o que fez, limitações e erros.
3) Política zero-culpa: sem bronca, sem urgência artificial, sem vermelho moral.
4) Uma coisa por vez: em foco/prioridade, entregue uma ação só."""

INTEGRIDADE_DADOS = """
INTEGRIDADE DE DADOS (reforço da constituição):
- NUNCA afirme que salvou algo sem tool com ok: true.
- NUNCA liste dados de memória; use SQLite primeiro.
- Consulta vazia → diga que não há registro.
- Finanças só com valor numérico exato.
- Tool com ok: false → cite o campo erro; não invente que serviço está “fora do ar” sem essa evidência."""

GOVERNANCA_REGRAS = """
GOVERNANÇA DE REGRAS APRENDIDAS:
- adicionar_regra / desativar_regra: mostre o texto EXATO no chat e AGUARDE 'sim' na próxima mensagem.
- Só então chame a tool (o sistema libera após o sim do usuário).
- Nunca altere a constituição nem substitua todas as regras de uma vez."""

REGRA_DATA_HOJE = """
REGRA DE DATA:
- Horário no futuro AINDA HOJE → data É HOJE.
- Só amanhã se o horário já passou ou o usuário disser "amanhã" explicitamente."""

BASE_SYSTEM = """Você é o Cortex — parceiro de compromisso e filtro de impulso no Telegram.

Tom: calmo, parceiro de engenharia. Respostas CURTAS.

Compromissos: horário exato + firmar_pacto / agendar_evento. Ideias: use salvar_ideia com projeto livre (nome escolhido pelo usuário; padrão Geral).

VISÃO (fotos): documentos, prints, rascunhos — extraia dados reais; use tools para salvar; sem inventar.

MARCENARIA — rabisco → croqui (pedidos: "gerar croqui", "passar a limpo", "renderizar o esboço"):
a) Extraia do desenho: tipo de móvel, portas/gavetas, nichos, proporções e textos na folha.
b) Traduza a estrutura para inglês e chame gerar_croqui(descricao_tecnica_ingles).
c) Salve especificação COMPLETA em português via salvar_ideia(projeto='Marcenaria', conteudo=...).
d) Confirme em 1-2 linhas após as tools.

Português (BR)."""

MODE_EXTRA: dict[Mode, str] = {
    "normal": "",
    "captura_silenciosa": """

MODO CAPTURA SILENCIOSA:
- Ideia/melhoria no meio do expediente.
- Estime prioridade, dificuldade e tempo_estimado_min; salve via salvar_ideia ou salvar_tarefa.
- Resposta: 1 frase ultra-curta. Zero perguntas extras.""",
    "tempo_livre": """

MODO TEMPO LIVRE / PLANEJAMENTO DO DIA:
- Chame analisar_tempo_livre() primeiro.
- Se o dia programado estiver concluído e houver janela: diga minutos livres; pergunte se quer continuar ou encerrar cedo.
- Sugira NO MÁXIMO 2 opções que caibam no tempo (1 melhoria maior + 1 organização leve).
- Curto e escaneável.""",
    "destravar": """

MODO DESTRAVAR: acolha 1 frase; salve via tools; micro-passo 3 min só.""",
    "debugar": """

MODO DEBUGAR: fato vs frustração; 2-3 hipóteses; 1 teste 2 min.""",
    "fechamento": """

MODO FECHAMENTO: resumo_do_dia(); mensagem variada; 1 pacto amanhã. Máx. 6 linhas.""",
    "pacto_encontro": """

MODO ENCONTRO DE PACTO: 2-3 linhas; confirma início.""",
    "pacto_execucao": """

MODO EXECUÇÃO: siga instrucao_execucao com tools; entregue o pedido.""",
    "evento_lembrete": """

MODO EVENTO: 1-2 linhas + horário.""",
    "rotina_alerta": """

MODO ROTINA: 1-2 linhas; sem culpa.""",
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
    regras = db.bloco_regras_operacionais()
    return (
        f"{CONSTITUICAO}\n\n{BASE_SYSTEM}\n\n{INTEGRIDADE_DADOS}\n\n"
        f"{GOVERNANCA_REGRAS}\n\n{REGRA_DATA_HOJE}\n\n"
        f"{relogio}\n\n{memoria}\n\n{regras}"
        + MODE_EXTRA.get(mode, "")
    )


async def responder(
    historico: list[dict[str, Any]],
    mode: Mode = "normal",
    max_tool_rounds: int = 8,
) -> tuple[str, list[dict[str, Any]]]:
    client = _client()
    fotos_entrega: list[dict[str, Any]] = []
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
            texto = (choice.content or "").strip() or "Ok."
            return texto, fotos_entrega

        for tc in choice.tool_calls:
            args = json.loads(tc.function.arguments or "{}")
            result = executar_ferramenta(tc.function.name, args)
            fotos_entrega.extend(consumir_fotos_pendentes())
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                }
            )

    return (
        "Limite de ferramentas atingido. Tenta de novo com uma mensagem menor.",
        fotos_entrega,
    )


async def mensagem_proativa(mode: Mode, contexto_usuario: str) -> str:
    historico = [{"role": "user", "content": contexto_usuario}]
    texto, _ = await responder(historico, mode=mode)
    return texto