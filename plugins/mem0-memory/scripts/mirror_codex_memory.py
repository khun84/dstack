#!/usr/bin/env python3
"""Mirror local Codex memory into self-hosted Mem0, one way and repeatable.

Source files (under MEM0_MIRROR_SOURCE_DIR, default ``~/.codex/memories``): ``memory_summary.md``,
``MEMORY.md`` and ``extensions/ad_hoc/notes/*.md``. Each file is cut into markdown chunks of at most
~1500 characters, each prefixed with its heading path. A run adds chunks whose sha256 is not in Mem0
yet and deletes mirrored memories whose sha256 is gone. It only ever lists, adds or deletes memories
with ``agent_id == "codex-memory"`` AND ``metadata.source == "codex-memory"`` from THIS machine; other
machines' mirrors and other agents' memories in the same user_id are never touched.

Settings: env vars, then ``~/.config/mem0/recall.env`` (same loader as the recall hook):
MEM0_BASE_URL (default http://localhost:18888), MEM0_USER_ID (required), MEM0_API_KEY (optional),
MEM0_MIRROR_MACHINE (default: short hostname; names this machine's mirror).

Usage: ``mirror_codex_memory.py [--dry-run | --self-test]``.
"""

import hashlib
import json
import math
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AGENT_ID = "codex-memory"
MAX_CHARS = 1500
MIN_CHARS = 80
# These "###" lists hold file paths and search words, not rules, so their bullets are packed together.
PACKED_HEADINGS = {"rollout_summary_files", "keywords"}
LIST_LIMIT = 1000
# GET /memories caps top_k at 1000 with no offset, so chunks are spread over 16 run_id buckets per machine,
# keyed by the first hex char of their sha256. Never change this mapping: memories in an old bucket would
# no longer be listed, so they would never be deleted.
BUCKETS = "0123456789abcdef"


def bucket(machine: str, sha: str) -> str:
    """Return the run_id bucket for a chunk: ``"codex-memory-<machine>-<first hex char>"``."""
    return f"{AGENT_ID}-{machine}-{sha[0]}"


def machine_name(settings: dict[str, str]) -> str:
    """Name this machine's mirror, so a run on one machine never deletes another machine's chunks."""
    raw = settings.get("MEM0_MIRROR_MACHINE") or socket.gethostname().split(".")[0]
    return re.sub(r"[^a-z0-9-]+", "-", raw.lower()).strip("-") or "default"

SECRET_PATTERNS = {
    "openai_key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "aws_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "tailscale_key": re.compile(r"\btskey-[a-z]+-[A-Za-z0-9]{6,}"),
    "bearer": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,}=*"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # shortcut: the value must hold a digit so prose like "token: internal_api_key" passes; an all-letter password is missed.
    "assignment": re.compile(
        r"(?i)\b(?:password|passwd|token|api_key|apikey|secret)\s*[=:]\s*[\"']?(?![$<{*])"
        r"(?=[^\s\"'<>{}`,;)]*\d)[^\s\"'<>{}`,;)]{8,}"),
}
# shortcut: "-", "_" and "/" break tokens so file slugs and paths pass; a base64url secret full of them is missed.
TOKEN_RE = re.compile(r"[A-Za-z0-9+=]{32,}")


def load_settings() -> dict[str, str]:
    """Read KEY=VALUE lines from ``~/.config/mem0/recall.env``; ``MEM0_*`` env vars win."""
    settings: dict[str, str] = {}
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "mem0" / "recall.env"
    if config.exists():
        for line in config.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and not line.lstrip().startswith("#"):
                settings[key.strip()] = value.strip().strip("'\"")
    settings.update({key: value for key, value in os.environ.items() if key.startswith("MEM0_")})
    return settings


def _entropy(token: str) -> float:
    """Shannon entropy of ``token`` in bits per character (hex tops out at 4.0, base64 near 6.0)."""
    return -sum(n / len(token) * math.log2(n / len(token)) for n in map(token.count, set(token)))


def secret_rule(text: str) -> str | None:
    """Return the name of the first secret rule ``text`` matches, or ``None`` when it looks clean.

    The high-entropy rule needs a 32+ char run with upper case, lower case and a digit, and entropy
    >= 4.5 bits/char, so git SHAs, UUIDs and file slugs (lower case, <= ~4.3) pass.
    The caller must never print the matched text; only the rule name is returned.
    """
    for name, pattern in SECRET_PATTERNS.items():
        if pattern.search(text):
            return name
    for token in TOKEN_RE.findall(text):
        if (re.search(r"[A-Z]", token) and re.search(r"[a-z]", token) and re.search(r"\d", token)
                and _entropy(token) >= 4.5):
            return "high_entropy"
    return None


def _pieces(lines: list[str]) -> list[str]:
    """Split one section body into paragraphs: a blank line or a top-level ``- `` bullet starts a new one.

    Code fences are kept whole. Returns stripped, non-empty pieces in source order.
    """
    pieces, current, in_fence = [], [], False
    for line in lines:
        starts = not in_fence and (not line.strip() or line.startswith(("- ", "* ", "#")))
        if starts and current:
            pieces.append("\n".join(current).strip())
            current = []
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if line.strip() or in_fence:
            current.append(line)
    if current:
        pieces.append("\n".join(current).strip())
    return [piece for piece in pieces if piece]


def chunk_markdown(text: str) -> list[tuple[str, str]]:
    """Cut one markdown file into self-contained chunks.

    A new unit starts at every ``#`` or ``##`` heading; deeper headings (``###``) stay inline as text.
    Inside a unit, each top-level bullet or paragraph becomes its own chunk, so one rule is one chunk.
    A piece shorter than ``MIN_CHARS`` (80) characters is merged with the next one, so headings and
    tiny bullets do not become noise chunks. Lists under a ``###`` heading named in
    ``PACKED_HEADINGS`` are instead packed greedily up to the cap. Every chunk is at most
    ``MAX_CHARS`` including the prefix; a piece that is still too long is hard-split on line, then
    character, boundaries.

    Returns:
      A list of ``(section, chunk_text)``. ``section`` is the heading path such as
      ``"Task Group: X > Task 1: Y"`` (empty before the first heading). ``chunk_text`` starts with
      ``"Codex memory > <section>: "`` so it reads alone.
    """
    units: list[tuple[list[str], list[str]]] = [([], [])]
    stack: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
        heading = None if in_fence else re.match(r"^(#{1,2})\s+(.*)", line)
        if heading:
            level = len(heading.group(1))
            stack = stack[:level - 1] + [heading.group(2).strip()]
            units.append((list(stack), []))
        else:
            units[-1][1].append(line)
    chunks = []
    for path, body in units:
        section = " > ".join(path)
        prefix = f"Codex memory > {section}: " if section else "Codex memory: "
        room = MAX_CHARS - len(prefix)
        groups: list[tuple[bool, list[str]]] = [(False, [])]
        for piece in _pieces(body):
            sub = re.match(r"^###+\s+(.*)", piece)
            if sub:
                groups.append((sub.group(1).strip().lower() in PACKED_HEADINGS, []))
            while len(piece) > room:
                cut = piece.rfind("\n", 0, room)
                cut = cut if cut > room // 2 else room
                groups[-1][1].append(piece[:cut].rstrip())
                piece = piece[cut:].lstrip()
            groups[-1][1].append(piece)
        current = ""
        for packed, parts in groups:
            for part in parts:
                if current and len(current) + 2 + len(part) > room:
                    chunks.append((section, prefix + current))
                    current = ""
                current = f"{current}\n\n{part}" if current else part
                if not packed and len(current) >= MIN_CHARS:
                    chunks.append((section, prefix + current))
                    current = ""
        if current:
            chunks.append((section, prefix + current))
    return chunks


def build_chunks(source: Path) -> tuple[dict[str, dict], list[tuple[str, str, str]]]:
    """Chunk every source file and drop chunks that look like they hold a secret.

    Returns:
      ``(kept, skipped)``. ``kept`` maps sha256 hex of the chunk text to
      ``{"text", "path", "section"}`` (duplicate texts collapse to one). ``skipped`` lists
      ``(path, section, rule_name)`` for each dropped chunk; it never holds the text.
    """
    notes = source / "extensions" / "ad_hoc" / "notes"
    files = [source / "memory_summary.md", source / "MEMORY.md"]
    files += sorted(notes.glob("*.md")) if notes.is_dir() else []
    kept, skipped = {}, []
    for file in files:
        if not file.is_file():
            continue
        rel = str(file.relative_to(source))
        for section, text in chunk_markdown(file.read_text(errors="replace")):
            rule = secret_rule(text)
            if rule:
                skipped.append((rel, section, rule))
                continue
            kept[hashlib.sha256(text.encode()).hexdigest()] = {"text": text, "path": rel, "section": section}
    return kept, skipped


class Mem0:
    """Minimal stdlib client for the Mem0 REST paths the local proxy allows."""

    def __init__(self, settings: dict[str, str]):
        self.base = settings.get("MEM0_BASE_URL", "http://localhost:18888").rstrip("/")
        self.user_id = settings["MEM0_USER_ID"]
        self.machine = machine_name(settings)
        self.headers = {"Content-Type": "application/json"}
        if settings.get("MEM0_API_KEY"):
            self.headers["X-API-Key"] = settings["MEM0_API_KEY"]

    def _call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data, self.headers, method=method)
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
        return json.loads(raw) if raw else None

    def list_mirrored(self) -> dict[str, list[str]]:
        """Return ``{sha256: [memory_id, ...]}`` for memories that are ours by BOTH agent_id and source.

        Lists each run_id bucket separately. Raises ``RuntimeError`` when any bucket returns the
        1000-row cap, because a partial view would cause duplicate adds.
        """
        results = []
        for char in BUCKETS:
            query = urllib.parse.urlencode({"user_id": self.user_id, "agent_id": AGENT_ID,
                                            "run_id": bucket(self.machine, char), "top_k": LIST_LIMIT})
            rows = self._call("GET", f"/memories?{query}").get("results", [])
            if len(rows) >= LIST_LIMIT:
                raise RuntimeError(f"bucket {char} returned {len(rows)} rows (the cap); refusing a partial sync")
            results += rows
        owned: dict[str, list[str]] = {}
        for memory in results:
            meta = memory.get("metadata") or {}
            if memory.get("agent_id") == AGENT_ID and meta.get("source") == AGENT_ID and meta.get("sha256"):
                owned.setdefault(meta["sha256"], []).append(memory["id"])
        return owned

    def add(self, sha: str, chunk: dict) -> None:
        self._call("POST", "/memories", {
            "messages": [{"role": "user", "content": chunk["text"]}],
            "user_id": self.user_id, "agent_id": AGENT_ID, "run_id": bucket(self.machine, sha), "infer": False,
            "metadata": {"source": AGENT_ID, "machine": self.machine, "path": chunk["path"],
                         "section": chunk["section"], "sha256": sha},
        })

    def delete(self, memory_id: str) -> None:
        self._call("DELETE", f"/memories/{urllib.parse.quote(memory_id)}")


def self_test() -> None:
    """Assert-based check of the chunker and the secret filter; exits non-zero on failure."""
    doc = "# Top\nintro\n\n## Sub\n### keywords\n- a\n- b\n```\n# not a heading\n```\n" + "- long\n" * 400
    chunks = chunk_markdown(doc)
    assert chunks[0] == ("Top", "Codex memory > Top: intro"), chunks[0]
    assert all(section == "Top > Sub" for section, _ in chunks[1:]), chunks
    assert "### keywords" in chunks[1][1] and "# not a heading" in chunks[1][1]
    assert all(len(text) <= MAX_CHARS for _, text in chunks), [len(t) for _, t in chunks]
    assert "".join(t for _, t in chunks).count("long") == 400
    rule = "- Use pnpm, never npm, for every package install and every dlx call in all of the repos."
    rules = f"## Prefs\n{rule}\n- tiny\n- " + "b" * 90
    rules += "\n### keywords\n- k1\n- k2\n"
    split = [text.split(": ", 1)[1] for _, text in chunk_markdown(rules)]
    assert split == [rule, "- tiny\n\n- " + "b" * 90, "### keywords\n\n- k1\n\n- k2"], split
    for bad in ["key sk-" + "a1B2" * 6, "ghp_" + "x" * 36, "Authorization: Bearer " + "abc.DEF-123" * 3,
                "-----BEGIN RSA PRIVATE KEY-----", "password=hunter2hunter2", "api_key: 9fK2LmQ8xZ",
                "AKIA" + "ABCDEFGHIJKLMNOP", "tskey-auth-k1234567", "v=" + "Zx9Qw3Rt7Yp1Lm5Nb8Vc2Hd6Gf4Js0Ka"]:
        assert secret_rule(bad), bad
    for good in ["commit 3f9a1c2e4b5d6f7081928374655647382910abcd", "id 019c6e27-e55b-73d1-87d8-4e01f1f75043",
                 "rollout_summaries/2026-11-24T02-53-48-E3a6-example_project_route_codepath.md",
                 "token=<redacted>", "api_key: ${MEM0_API_KEY}", "set the token: internal_api_key header",
                 "tskey- prefix is a Tailscale key"]:
        assert secret_rule(good) is None, good
    assert machine_name({"MEM0_MIRROR_MACHINE": "Work.MBP Primary"}) == "work-mbp-primary"
    assert bucket("work-mbp", "a1") == "codex-memory-work-mbp-a"
    print("self-test ok")


def main() -> int:
    if "--self-test" in sys.argv:
        self_test()
        return 0
    started = time.monotonic()
    source = Path(os.environ.get("MEM0_MIRROR_SOURCE_DIR", Path.home() / ".codex" / "memories")).expanduser()
    kept, skipped = build_chunks(source)
    client = Mem0(load_settings())
    owned = client.list_mirrored()
    to_add = [sha for sha in kept if sha not in owned]
    to_delete = [mid for sha, ids in owned.items() for mid in (ids if sha not in kept else ids[1:])]
    print(f"chunks={len(kept)} skipped_secret={len(skipped)} existing={sum(map(len, owned.values()))} "
          f"to_add={len(to_add)} to_delete={len(to_delete)} machine={client.machine}")
    for rel, section, rule in skipped:
        print(f"  skipped [{rule}] {rel} :: {section[:100]}")
    if "--dry-run" in sys.argv:
        return 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda sha: client.add(sha, kept[sha]), to_add))
        list(pool.map(client.delete, to_delete))
    print(f"added={len(to_add)} deleted={len(to_delete)} wall={time.monotonic() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
