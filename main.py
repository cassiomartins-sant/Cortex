"""Bot Telegram — Cortex (produtividade e foco)."""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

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
from agent import responder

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
_HISTORY: dict[int, list[dict[str, str]]] = {}
_MAX_HISTORY = 12


def _authorized(update: Update) -> bool:
    user = update.effective_user
    if not user or ALLOWED_USER_ID == 0:
        return False
    return user.id == ALLOWED_USER_ID


async def _deny(update: Update) -> None:
    if update.message:
        await update.message.reply_text("Este bot é privado.")


def _append_history(chat_id: int, role: str, content: str) -> None:
    hist = _HISTORY.setdefault(chat_id, [])
    hist.append({"role": role, "content": content})
    if len(hist) > _MAX_HISTORY:
        _HISTORY[chat_id] = hist[-_MAX_HISTORY:]


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    await update.message.reply_text(
        "Cortex online.\n\n"
        "/foco — uma tarefa só\n"
        "/destravar — bagunça → micro-passo\n"
        "/debugar — trava técnica\n"
        "/limpar — zera o contexto da conversa\n\n"
        "Texto ou áudio: registro rápido ou conversa."
    )


async def cmd_limpar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    _HISTORY.pop(update.effective_chat.id, None)
    await update.message.reply_text("Contexto limpo.")


async def cmd_foco(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    t = db.escolher_tarefa_foco()
    if not t:
        await update.message.reply_text("Nenhuma tarefa pendente. Manda algo pra registrar.")
        return
    await update.message.reply_text(
        f"**Agora:** {t['descricao']}\n"
        f"(id {t['id']} — concluiu? diga \"feito {t['id']}\")",
        parse_mode="Markdown",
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


async def _agent_reply(
    update: Update,
    user_text: str,
    mode: str = "normal",
) -> None:
    chat_id = update.effective_chat.id
    _append_history(chat_id, "user", user_text)
    try:
        reply = await responder(_HISTORY[chat_id], mode=mode)  # type: ignore[arg-type]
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
    _append_history(chat_id, "assistant", reply)
    await update.message.reply_text(reply)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await _deny(update)
        return
    text = (update.message.text or "").strip()
    if not text:
        return

    lower = text.lower()
    if lower.startswith("feito "):
        parts = text.split()
        if len(parts) >= 2 and parts[1].isdigit():
            if db.concluir_tarefa(int(parts[1])):
                await update.message.reply_text(f"Tarefa {parts[1]} concluída.")
            else:
                await update.message.reply_text("ID não encontrado ou já concluída.")
            return

    if "o que tenho pra fazer" in lower or "o que tenho para fazer" in lower:
        await cmd_foco(update, context)
        return

    await _agent_reply(update, text, mode="normal")


_whisper_model = None


def _transcribe_local(path: Path) -> str:
    global _whisper_model
    from faster_whisper import WhisperModel

    if _whisper_model is None:
        model_name = os.environ.get("WHISPER_MODEL", "base")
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
        mode = os.environ.get("WHISPER_MODE", "api").lower()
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

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("foco", cmd_foco))
    app.add_handler(CommandHandler("destravar", cmd_destravar))
    app.add_handler(CommandHandler("debugar", cmd_debugar))
    app.add_handler(CommandHandler("limpar", cmd_limpar))
    app.add_handler(MessageHandler(filters.VOICE, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))

    logger.info("Cortex iniciando (user_id=%s)", ALLOWED_USER_ID)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()