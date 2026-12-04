#!/usr/bin/env bash
# Deploy do Cortex na VPS (rode no terminal da Hostinger — não no seu PC).
# Uso:
#   chmod +x deploy.sh && ./deploy.sh
# Primeira vez:
#   APP_DIR=~/Cortex GITHUB_REPO=https://github.com/cassiomartins-sant/Cortex.git ./deploy.sh --bootstrap

set -euo pipefail

APP_DIR="${APP_DIR:-$HOME/Cortex}"
GITHUB_REPO="${GITHUB_REPO:-https://github.com/cassiomartins-sant/Cortex.git}"
BRANCH="${BRANCH:-main}"
PYTHON="${PYTHON:-python3}"

# DEPLOY_BRANCH no .env da VPS (ex.: pessoal) sobrescreve o default main.
load_deploy_branch() {
  local envfile="${1:-}"
  [[ -n "$envfile" && -f "$envfile" ]] || return 0
  local val
  val=$(grep -E '^DEPLOY_BRANCH=' "$envfile" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^["'\'']//' -e 's/["'\'']$//')
  if [[ -n "$val" ]]; then
    BRANCH="$val"
  fi
}
SERVICE_NAME="${SERVICE_NAME:-cortex-bot}"
VENV_DIR="${APP_DIR}/.venv"

log() { printf '[deploy] %s\n' "$*"; }

bootstrap() {
  if [[ -d "$APP_DIR/.git" ]]; then
    log "Repositório já existe em $APP_DIR"
  else
    log "Clonando $GITHUB_REPO → $APP_DIR"
    git clone --branch "$BRANCH" "$GITHUB_REPO" "$APP_DIR"
  fi
  cd "$APP_DIR"
  if [[ ! -f .env ]]; then
    log "Crie o .env a partir do exemplo:"
    log "  cp .env.example .env && nano .env"
    log "Preencha TELEGRAM_*, LLM_* e TIMEZONE/CHECKIN_HORARIO antes de iniciar o bot."
    cp -n .env.example .env 2>/dev/null || true
  fi
}

update_code() {
  cd "$APP_DIR"
  log "Atualizando código (git pull)…"
  git fetch origin "$BRANCH"
  git checkout "$BRANCH"
  git pull --ff-only origin "$BRANCH"
}

install_deps() {
  cd "$APP_DIR"
  if [[ ! -d "$VENV_DIR" ]]; then
    log "Criando venv em $VENV_DIR"
    "$PYTHON" -m venv "$VENV_DIR"
  fi
  # shellcheck source=/dev/null
  source "$VENV_DIR/bin/activate"
  pip install -U pip wheel
  pip install -r requirements.txt
}

install_systemd() {
  cd "$APP_DIR"
  UNIT="/etc/systemd/system/${SERVICE_NAME}.service"
  if [[ $(id -u) -ne 0 ]]; then
    log "Para instalar systemd, rode: sudo ./deploy.sh --install-service"
    return 0
  fi
  cat >"$UNIT" <<EOF
[Unit]
Description=Cortex Telegram Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${SVC_USER:-$SUDO_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=${VENV_DIR}/bin/python main.py
Restart=on-failure
RestartSec=15

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "$SERVICE_NAME"
  systemctl restart "$SERVICE_NAME"
  log "Serviço $SERVICE_NAME ativo. Status: systemctl status $SERVICE_NAME"
}

start_foreground_hint() {
  log "Sem systemd? Rode em screen/tmux:"
  log "  cd $APP_DIR && source .venv/bin/activate && python main.py"
}

warn_pessoal_hf_token() {
  if [[ "${BRANCH:-}" != "pessoal" ]]; then
    return 0
  fi
  local envfile="${APP_DIR}/.env"
  [[ -f "$envfile" ]] || return 0
  if grep -qE '^(HF_API_TOKEN|HF_TOKEN|HUGGINGFACE_API_TOKEN)=.+' "$envfile" 2>/dev/null; then
    return 0
  fi
  log "AVISO: branch pessoal sem HF_API_TOKEN no .env — gerar_croqui não vai funcionar."
  log "  Adicione: HF_API_TOKEN=hf_... (Inference Providers em huggingface.co/settings/tokens)"
}

restart_service() {
  warn_pessoal_hf_token
  if systemctl is-active --quiet "$SERVICE_NAME" 2>/dev/null; then
    log "Reiniciando $SERVICE_NAME…"
    sudo systemctl restart "$SERVICE_NAME"
  else
    log "Serviço $SERVICE_NAME não encontrado. Use --install-service ou rode manualmente."
    start_foreground_hint
  fi
}

main() {
  load_deploy_branch "${APP_DIR}/.env"
  case "${1:-}" in
    --bootstrap)
      bootstrap
      install_deps
      log "Bootstrap OK. Edite .env e depois: ./deploy.sh"
      ;;
    --install-service)
      install_deps
      SVC_USER="${SVC_USER:-$(whoami)}"
      install_systemd
      ;;
    --install-webhook)
      install_deps
      UNIT_SRC="${APP_DIR}/infra/systemd/cortex-deploy-webhook.service"
      UNIT_DST="/etc/systemd/system/cortex-deploy-webhook.service"
      if [[ $(id -u) -ne 0 ]]; then
        log "Rode: sudo ./deploy.sh --install-webhook"
        exit 1
      fi
      if [[ ! -f "$UNIT_SRC" ]]; then
        log "Arquivo ausente: $UNIT_SRC"
        exit 1
      fi
      sed "s|/root/Cortex|${APP_DIR}|g" "$UNIT_SRC" >"$UNIT_DST"
      sed -i "s|^User=.*|User=${SVC_USER:-root}|" "$UNIT_DST"
      systemctl daemon-reload
      systemctl enable cortex-deploy-webhook
      systemctl restart cortex-deploy-webhook
      log "Webhook em http://127.0.0.1:18787 — configure Cloudflare Tunnel (docs/CLOUDFLARE-DEPLOY.md)"
      ;;
    --help|-h)
      sed -n '2,8p' "$0"
      exit 0
      ;;
    *)
      [[ -d "$APP_DIR" ]] || bootstrap
      update_code
      install_deps
      restart_service
      log "Deploy concluído (branch: $BRANCH)."
      ;;
  esac
}

main "$@"