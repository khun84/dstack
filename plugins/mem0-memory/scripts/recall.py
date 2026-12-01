#!/usr/bin/env python3
"""Add matching Mem0 memories to the model context on every prompt (UserPromptSubmit).

Codex passes the prompt as the ``prompt`` field of the stdin JSON, and plain stdout
reaches the model. Settings come from env vars, then ``~/.config/mem0/recall.env``:
MEM0_BASE_URL (default http://localhost:18888), MEM0_USER_ID (required),
MEM0_API_KEY (optional; leave unset when a local proxy adds it), MEM0_RECALL_TOP_K (default 5),
MEM0_RECALL_MIN_SCORE (default 0.55).

Fail-open: any error prints nothing and exits 0, so a down server never blocks a prompt.
"""

import json
import os
import sys
import urllib.request
from pathlib import Path


def load_settings() -> dict[str, str]:
    """Read KEY=VALUE lines from the config file; env vars win."""
    settings: dict[str, str] = {}
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "mem0" / "recall.env"
    if config.exists():
        for line in config.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                settings[key.strip()] = value.strip().strip("'\"")
    settings.update({key: value for key, value in os.environ.items() if key.startswith("MEM0_")})
    return settings


def recall(prompt: str, settings: dict[str, str]) -> list[str]:
    """Return the memory texts that best match the prompt."""
    body = {"query": prompt[:2000], "top_k": int(settings.get("MEM0_RECALL_TOP_K", "5")),
            "filters": {"user_id": settings["MEM0_USER_ID"]}}
    headers = {"Content-Type": "application/json"}
    if settings.get("MEM0_API_KEY"):
        headers["X-API-Key"] = settings["MEM0_API_KEY"]
    base = settings.get("MEM0_BASE_URL", "http://localhost:18888").rstrip("/")
    request = urllib.request.Request(f"{base}/search", json.dumps(body).encode(), headers)
    with urllib.request.urlopen(request, timeout=5) as response:
        results = json.load(response).get("results", [])
    # shortcut: 0.55 comes from 3 test queries on 22 memories (hits ~0.62, noise <=0.51); re-tune as the store grows.
    min_score = float(settings.get("MEM0_RECALL_MIN_SCORE", "0.55"))
    return [hit["memory"] for hit in results if hit.get("memory") and hit.get("score", 0) >= min_score]


def main() -> int:
    try:
        prompt = json.load(sys.stdin).get("prompt", "").strip()
        if prompt:
            memories = recall(prompt, load_settings())
            if memories:
                print("Memories from Mem0 that may relate to this prompt (they can be outdated; the user's words win):")
                print("\n".join(f"- {' '.join(memory.split())[:300]}" for memory in memories))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
