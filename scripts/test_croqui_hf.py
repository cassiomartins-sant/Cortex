#!/usr/bin/env python3
"""Testa gerar_croqui localmente (lê .env; padrão Pollinations grátis). Uso: python scripts/test_croqui_hf.py"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from tools import _gerar_croqui_imagem, croqui_imagem_configurado  # noqa: E402


def main() -> None:
    if not croqui_imagem_configurado():
        print("ERRO: HF_API_TOKEN vazio no .env")
        sys.exit(1)
    data = _gerar_croqui_imagem("simple wooden wall cabinet, two doors, isometric")
    out = ROOT / "data" / "test_croqui.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    print(f"OK: {len(data)} bytes → {out}")


if __name__ == "__main__":
    main()