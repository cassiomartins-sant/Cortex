"""Bot Telegram — Cortex (produtividade, foco e pactos)."""

from __future__ import annotations

import base64
import logging
import os
import sys
import tempfile
from io import BytesIO
from typing import Any
from datetime import time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from openai import AsyncOpenAI
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import database as db
import tools as cortex_tools
from agent import mensagem_proativa, responder

_ROOT = Path(__file__).resolve().parent
_ENV_FILE = _ROOT / ".env"
load_dotenv(_ENV_FILE)


def _die(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
    if sys.platform == "win32":
        try:
            input("\nPressione Enter para fechar...")
        except EOFError:
            pass
    raise SystemExit(1)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("cortex")

ALLOWED_USER_ID = int(os.environ.get("TELEGRAM_USER_ID", "0"))
_HISTORY: dict[int, list[dict[str, Any]]] = {}
_MAX_HISTORY = int(os.environ.get("CHAT_HISTORY_LIMIT", "40"))
PACTO_JANELA_MIN = int(os.environ.get("PACTO_JANELA_MIN", "15"))
PACTO_SILENCIO_MIN = int(os.environ.get("PACTO_SILENCIO_MIN", "15"))


def _tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TIMEZONE", "America/Sao_Paulo"))


def _parse_hora_env(var: str, default: str) -> dtime:
    raw = os.environ.get(var, default)
    try:
        h, m = raw.strip().split(":")
        return dtime(hour=int(h), minute=int(m), tzinfo=_tz())
    except ValueError:
        logger.warning("%s inválido (%r), usando %s", var, raw, default)
        h, m = default.split(":")
        return dtime(hour=int(h), minute=int(m), tzinfo=_tz())


def _authorized(update: Update) -> bool:
    user = update.effective_user
    if not user or ALLOWED_USER_ID == 0:
        return False
    return user.id == ALLOWED_USER_ID


async def _deny(update: Update) -> None:
    if update.message:
        await update.message.reply_text("Este bot é privado.")


def _get_history(chat_id: int) -> list[dict[str, Any]]:
    if chat_id not in _HISTORY:
        _HISTORY[chat_id] = db.carregar_historico(chat_id, _MAX_HISTORY)
    return _HISTORY[chat_id]


def _historico_log_text(content: str | list[dict[str, Any]]) -> str:
    if isinstance(content, str):
        return content
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            return str(part.get("text", "")) + " [foto]"
    return "[foto]"


def _append_history(chat_id: int, role: str, content: str | list[dict[str, Any]]) -> None:
    hist = _get_history(chat_id)
    hist.append({"role": role, "content": content})
    db.salvar_mensagem_historico(chat_id, role, _historico_log_text(content))
    if len(hist) > _MAX_HISTORY:
        _HISTORY[chat_id] = hist[-_MAX_HISTORY:]
    if role == "user":
        db.registrar_mensagem_usuario()


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    await update.message.reply_text(
        "Cortex online — parceiro de compromisso.\n\n"
        "/foco — uma coisa só (pacto de hoje primeiro)\n"
        "/fechamento — pacto noturno / descarregar o dia\n"
        "/regras — regras aprendidas (sem IA)\n"
        "/destravar — bagunça → micro-passo\n"
        "/debugar — trava técnica\n"
        "/limpar — zera contexto da conversa\n\n"
        "Texto, áudio ou foto: registros, NF, rascunhos e croquis."
    )


async def cmd_regras(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    regras = db.listar_regras(apenas_ativas=False)
    if not regras:
        await update.message.reply_text("Nenhuma regra aprendida no banco.")
        return
    linhas = []
    for r in regras:
        status = "ativa" if int(r["ativa"]) else "inativa"
        linhas.append(f"{r['id']} [{status}] {r['regra']}")
    await update.message.reply_text("Regras:\n" + "\n".join(linhas[:40]))


async def cmd_limpar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    chat_id = update.effective_chat.id
    _HISTORY.pop(chat_id, None)
    db.limpar_historico(chat_id)
    await update.message.reply_text("Contexto limpo.")


async def cmd_foco(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    t = db.escolher_tarefa_foco()
    if not t:
        await update.message.reply_text("Nada pendente. Quer firmar um pacto com hora?")
        return
    if t.get("origem") == "pacto":
        await update.message.reply_text(
            f"**Pacto de hoje ({t.get('data_hora', '')}):** {t['descricao']}\n"
            f"(pacto {t['id']} — concluiu? diga \"pacto feito {t['id']}\")",
            parse_mode="Markdown",
        )
        return
    await update.message.reply_text(
        f"**Agora:** {t['descricao']}\n"
        f"(id {t['id']} — concluiu? diga \"feito {t['id']}\")",
        parse_mode="Markdown",
    )


async def _rodar_fechamento(bot, chat_id: int) -> str | None:
    texto_interno = (
        "Check-in de fechamento do dia. Chame resumo_do_dia, comente o dia com leveza "
        "e convide a firmar um pacto com hora para amanhã."
    )
    try:
        return await mensagem_proativa("fechamento", texto_interno)
    except Exception:
        logger.exception("fechamento LLM falhou")
        return None


async def cmd_fechamento(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    await update.message.chat.send_action("typing")
    msg = await _rodar_fechamento(context.bot, update.effective_chat.id)
    if msg:
        await update.message.reply_text(msg)
    else:
        await update.message.reply_text(
            "Não consegui gerar o fechamento agora. Tenta de novo em instantes."
        )


async def cmd_destravar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    texto = (
        update.message.text or ""
    ).replace("/destravar", "", 1).strip() or "Preciso destravar; cabeça cheia."
    await _agent_reply(update, texto, mode="destravar")


async def cmd_debugar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    texto = (update.message.text or "").replace("/debugar", "", 1).strip()
    if not texto:
        await update.message.reply_text("Conta o que travou depois de /debugar")
        return
    await _agent_reply(update, texto, mode="debugar")


async def _enviar_fotos_pendentes(update: Update, fotos: list[dict[str, Any]]) -> None:
    for foto in fotos:
        data = foto.get("data")
        if not data:
            continue
        await update.message.reply_photo(
            photo=BytesIO(data),
            caption=foto.get("caption"),
        )


async def _agent_reply_content(
    update: Update,
    user_content: str | list[dict[str, Any]],
    mode: str = "normal",
) -> None:
    chat_id = update.effective_chat.id
    _append_history(chat_id, "user", user_content)
    try:
        reply, fotos = await responder(_get_history(chat_id), mode=mode)  # type: ignore[arg-type]
    except Exception as e:
        logger.exception("LLM error")
        msg = "Falha no modelo. Confere .env (LLM_*)."
        status = getattr(e, "status_code", None)
        if status == 429:
            msg = (
                "Cota da API (429) — no Gemini costuma ser limite por minuto/dia no plano grátis. "
                "Espera ~1 min e tenta de novo; ou no .env use LLM_MODEL=gemini-3.5-flash-lite. "
                "Cada mensagem pode gastar 2+ chamadas (tools)."
            )
        elif status == 401:
            msg = "API key inválida ou expirada (401). Confere LLM_API_KEY no .env."
        elif status == 404:
            msg = "Modelo não encontrado (404). Confere LLM_MODEL e LLM_BASE_URL no .env."
        await update.message.reply_text(msg)
        return
    await _enviar_fotos_pendentes(update, fotos)
    _append_history(chat_id, "assistant", reply)
    await update.message.reply_text(reply)


async def _agent_reply(
    update: Update,
    user_text: str,
    mode: str = "normal",
) -> None:
    await _agent_reply_content(update, user_text, mode=mode)


_CONFIRM_FRASES = frozenset(
    {"sim", "confirmo", "pode salvar", "ok salva", "ok, salva", "sim pode", "confirmado"}
)
_TEMPO_LIVRE_MARKERS = (
    "como está o planejamento",
    "planejamento para o dia",
    "tenho um tempo livre",
    "tempo livre agora",
    "o que faço agora",
)
_CAPTURA_MARKERS = (
    "ideia:",
    "melhoria:",
    "guarda isso",
    "anotar",
    "backlog",
    "sugestão:",
    "sugestao:",
    "registrar ideia",
)


def _is_confirmacao(text: str) -> bool:
    lower = text.lower().strip()
    return lower in _CONFIRM_FRASES or lower.startswith(("sim ", "confirmo "))


def _modo_para_texto(lower: str) -> str:
    if any(m in lower for m in _TEMPO_LIVRE_MARKERS):
        return "tempo_livre"
    if any(m in lower for m in _CAPTURA_MARKERS):
        return "captura_silenciosa"
    return "normal"


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    text = (update.message.text or "").strip()
    if not text:
        return

    lower = text.lower()
    parts = text.split()

    if _is_confirmacao(text) and db.pendente_regra():
        db.liberar_confirmacao_regra()

    if len(parts) >= 3 and parts[0].lower() == "pacto" and parts[1].lower() == "feito" and parts[2].isdigit():
        if db.concluir_compromisso(int(parts[2])):
            await update.message.reply_text(f"Pacto {parts[2]} concluído.")
        else:
            await update.message.reply_text("Pacto não encontrado ou já concluído.")
        return

    if lower.startswith("feito "):
        if len(parts) >= 2 and parts[1].isdigit():
            if db.concluir_tarefa(int(parts[1])):
                await update.message.reply_text(f"Tarefa {parts[1]} concluída.")
            else:
                await update.message.reply_text("ID não encontrado ou já concluída.")
            return

    if "o que tenho pra fazer" in lower or "o que tenho para fazer" in lower:
        await cmd_foco(update, context)
        return

    mode = _modo_para_texto(lower)
    await _agent_reply(update, text, mode=mode)


_whisper_model = None


def _transcribe_local(path: Path) -> str:
    global _whisper_model
    from faster_whisper import WhisperModel

    if _whisper_model is None:
        model_name = os.environ.get("WHISPER_MODEL", "tiny")
        _whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _ = _whisper_model.transcribe(str(path), language="pt")
    return " ".join(s.text.strip() for s in segments).strip()


async def _transcribe_api(path: Path) -> str:
    client = AsyncOpenAI(
        api_key=os.environ.get("LLM_API_KEY", ""),
        base_url=os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1"),
    )
    with path.open("rb") as f:
        tr = await client.audio.transcriptions.create(
            model=os.environ.get("WHISPER_API_MODEL", "whisper-1"),
            file=f,
        )
    return (tr.text or "").strip()


_FOTO_LEGENDA_PADRAO = (
    "Analise esta imagem no contexto das minhas tarefas, finanças ou projetos da marcenaria."
)


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    if not update.message or not update.message.photo:
        return

    await update.message.chat.send_action("typing")
    photo = update.message.photo[-1]
    file = await context.bot.get_file(photo.file_id)
    buf = BytesIO()
    await file.download_to_memory(buf)
    raw = buf.getvalue()
    if not raw:
        await update.message.reply_text("Não consegui baixar a foto.")
        return

    b64 = base64.standard_b64encode(raw).decode("ascii")
    data_url = f"data:image/jpeg;base64,{b64}"
    caption = (update.message.caption or "").strip() or _FOTO_LEGENDA_PADRAO
    user_content: list[dict[str, Any]] = [
        {"type": "text", "text": caption},
        {"type": "image_url", "image_url": {"url": data_url}},
    ]
    mode = _modo_para_texto(caption.lower())
    await _agent_reply_content(update, user_content, mode=mode)


async def on_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    if not update.message or not update.message.voice:
        return

    await update.message.chat.send_action("typing")
    voice = update.message.voice
    file = await context.bot.get_file(voice.file_id)

    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        await file.download_to_drive(str(tmp_path))
        mode = os.environ.get("WHISPER_MODE", "local").lower()
        if mode == "local":
            text = _transcribe_local(tmp_path)
        else:
            text = await _transcribe_api(tmp_path)
    except Exception:
        logger.exception("transcription failed")
        await update.message.reply_text("Não consegui transcrever. Tenta texto ou WHISPER_MODE=local.")
        return
    finally:
        tmp_path.unlink(missing_ok=True)

    if not text:
        await update.message.reply_text("Áudio vazio ou incompreensível.")
        return

    await update.message.reply_text(f"🎙 {text}")
    await _agent_reply(update, text, mode="normal")


async def job_checkin_noturno(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = ALLOWED_USER_ID
    msg = await _rodar_fechamento(context.bot, chat_id)
    if msg:
        await context.bot.send_message(chat_id=chat_id, text=msg)


async def job_verificar_compromissos(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = ALLOWED_USER_ID
    hoje = db.agora_local().strftime("%Y-%m-%d")

    for r in db.rotinas_para_alerta():
        ctx = f"Rotina id={r['id']}: {r['titulo']} às {r['horario']}."
        try:
            msg = await mensagem_proativa("rotina_alerta", ctx)
            await context.bot.send_message(chat_id=chat_id, text=msg)
            db.marcar_rotina_aviso(int(r["id"]), hoje)
        except Exception:
            logger.exception("rotina id=%s", r["id"])

    for p in db.pactos_para_encontro(janela_minutos=PACTO_JANELA_MIN):
        instr = (p.get("instrucao_execucao") or "").strip()
        if not instr and db.usuario_ativo_recente(PACTO_SILENCIO_MIN):
            db.marcar_avisado(int(p["id"]))
            logger.info("pacto %s silenciado (usuário ativo)", p["id"])
            continue
        try:
            if instr:
                ctx = (
                    f"Pacto id={p['id']}, título={p['titulo']}, horário={p['data_hora']}.\n"
                    f"instrucao_execucao: {instr}"
                )
                msg = await mensagem_proativa("pacto_execucao", ctx)
            else:
                ctx = (
                    f"Pacto id={p['id']}, título={p['titulo']}, horário combinado={p['data_hora']}. "
                    "Você acabou de chegar no horário."
                )
                msg = await mensagem_proativa("pacto_encontro", ctx)
            await context.bot.send_message(chat_id=chat_id, text=msg)
            db.marcar_avisado(int(p["id"]))
        except Exception:
            logger.exception("encontro pacto id=%s", p["id"])

    for e in db.eventos_para_lembrete(30):
        ctx = f"Evento id={e['id']}: {e['titulo']} às {e['data_hora']}."
        try:
            msg = await mensagem_proativa("evento_lembrete", ctx)
            await context.bot.send_message(chat_id=chat_id, text=msg)
            db.marcar_avisado(int(e["id"]))
        except Exception:
            logger.exception("lembrete evento id=%s", e["id"])


async def post_init(application: Application) -> None:
    jq = application.job_queue
    if jq is None:
        logger.error(
            "JobQueue indisponível. Instale: pip install \"python-telegram-bot[job-queue]\""
        )
        return

    hora = _parse_hora_env("CHECKIN_HORARIO", "20:30")
    jq.run_daily(
        job_checkin_noturno,
        time=hora,
        name="checkin_noturno",
    )
    jq.run_repeating(
        job_verificar_compromissos,
        interval=60,
        first=15,
        name="verificar_compromissos",
    )
    logger.info("Jobs: fechamento %s, verificador 60s (%s)", hora, _tz())


def main() -> None:
    if not _ENV_FILE.is_file():
        _die(
            "Arquivo .env não encontrado.\n"
            "1) Copie .env.example para .env\n"
            "2) Preencha token, ID e API key no .env (o app não lê só o .env.example)\n"
            "   PowerShell: Copy-Item .env.example .env"
        )

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        _die("Defina TELEGRAM_BOT_TOKEN no arquivo .env")
    if ALLOWED_USER_ID == 0:
        _die("Defina TELEGRAM_USER_ID no arquivo .env")

    db_path = os.environ.get("DATABASE_PATH", "./data/cortex.db")
    db.configure(db_path)
    db.init_db()

    app = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .build()
    )
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("regras", cmd_regras))
    app.add_handler(CommandHandler("foco", cmd_foco))
    app.add_handler(CommandHandler("fechamento", cmd_fechamento))
    app.add_handler(CommandHandler("destravar", cmd_destravar))
    app.add_handler(CommandHandler("debugar", cmd_debugar))
    app.add_handler(CommandHandler("limpar", cmd_limpar))
    app.add_handler(MessageHandler(filters.PHOTO, on_photo))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    _croqui_ok = getattr(cortex_tools, "croqui_imagem_configurado", None)
    if _croqui_ok and _croqui_ok():
        logger.info("gerar_croqui: HF_API_TOKEN carregado")
    elif _croqui_ok:
        logger.warning(
            "gerar_croqui indisponível: HF_API_TOKEN vazio no .env — "
            "croquis não serão gerados até configurar (Inference Providers)."
        )
    logger.info("Cortex iniciando (user_id=%s)", ALLOWED_USER_ID)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()