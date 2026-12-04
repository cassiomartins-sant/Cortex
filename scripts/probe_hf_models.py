#!/usr/bin/env python3
"""Probe HF image models/providers (run on VPS with .env loaded)."""
from __future__ import annotations

import os
import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from huggingface_hub import InferenceClient  # noqa: E402


def main() -> None:
    token = os.environ.get("HF_API_TOKEN", "").strip()
    if not token:
        print("NO_TOKEN")
        sys.exit(1)
    prompt = "clean line drawing wooden cabinet isometric white background"
    for prov in ("auto", "replicate", "fal-ai"):
        for model in (
            "black-forest-labs/FLUX.1-schnell",
            "stabilityai/stable-diffusion-xl-base-1.0",
            "ByteDance/SDXL-Lightning",
        ):
            try:
                client = InferenceClient(api_key=token, provider=prov)
                img = client.text_to_image(prompt, model=model)
                buf = BytesIO()
                img.save(buf, format="PNG")
                print(f"OK\t{prov}\t{model}\t{len(buf.getvalue())}")
            except Exception as exc:
                msg = str(exc).replace("\n", " ")[:140]
                print(f"FAIL\t{prov}\t{model}\t{msg}")


if __name__ == "__main__":
    main()