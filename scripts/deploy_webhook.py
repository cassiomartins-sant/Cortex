#!/usr/bin/env python3
"""Webhook local que executa ./deploy.sh — exponha apenas via Cloudflare Tunnel."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEPLOY_SCRIPT = ROOT / "deploy.sh"
DEFAULT_PORT = 18787
MAX_LOG_CHARS = 12_000


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _run_deploy() -> tuple[int, str]:
    if not DEPLOY_SCRIPT.is_file():
        return 1, f"deploy.sh não encontrado em {DEPLOY_SCRIPT}"
    env = os.environ.copy()
    envfile = ROOT / ".env"
    if envfile.is_file():
        # deploy.sh lê .env para DEPLOY_BRANCH; webhook carrega o secret do systemd EnvironmentFile
        pass
    proc = subprocess.run(
        ["bash", str(DEPLOY_SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=600,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    if len(out) > MAX_LOG_CHARS:
        out = out[-MAX_LOG_CHARS:]
    return proc.returncode, out


class DeployHandler(BaseHTTPRequestHandler):
    server_version = "CortexDeployWebhook/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - - [%s] %s\n" % (self.client_address[0], self.log_date_time_string(), fmt % args))

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        expected = os.environ.get("DEPLOY_WEBHOOK_SECRET", "").strip()
        if not expected or len(expected) < 24:
            return False
        auth = self.headers.get("Authorization", "")
        if auth == f"Bearer {expected}":
            return True
        hdr = os.environ.get("DEPLOY_WEBHOOK_HEADER", "X-Deploy-Secret")
        return self.headers.get(hdr, "") == expected

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": "cortex-deploy-webhook",
                    "app_dir": str(ROOT),
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "not_found"})

    def do_POST(self) -> None:
        if self.path.rstrip("/") != "/deploy":
            self._send_json(404, {"ok": False, "error": "not_found"})
            return
        if not os.environ.get("DEPLOY_WEBHOOK_SECRET", "").strip():
            self._send_json(
                503,
                {
                    "ok": False,
                    "error": "DEPLOY_WEBHOOK_SECRET não configurado no .env da VPS",
                },
            )
            return
        if not self._authorized():
            self._send_json(401, {"ok": False, "error": "unauthorized"})
            return
        code, log = _run_deploy()
        self._send_json(
            200 if code == 0 else 500,
            {"ok": code == 0, "exit_code": code, "log_tail": log},
        )


def main() -> None:
    host = os.environ.get("DEPLOY_WEBHOOK_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = _env_int("DEPLOY_WEBHOOK_PORT", DEFAULT_PORT)
    httpd = HTTPServer((host, port), DeployHandler)
    print(f"[deploy-webhook] escutando em http://{host}:{port} (POST /deploy, GET /health)", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()