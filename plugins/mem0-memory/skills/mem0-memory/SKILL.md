---
name: mem0-memory
description: Set up or run the Mem0 memory plugin. Use when the user asks to connect this machine to Mem0, check memory recall, or mirror (sync) local Codex memory into Mem0.
---

# Mem0 memory

The plugin has two parts:

- A `UserPromptSubmit` hook (`scripts/recall.py`). On every prompt it searches Mem0 and prints up to 5 matching memories (score 0.55 or higher). It prints nothing on any error.
- A mirror script (`scripts/mirror_codex_memory.py`). It copies `memory_summary.md`, `MEMORY.md` and the ad-hoc notes from `~/.codex/memories` into Mem0. Each machine has its own mirror, so a run on one machine never deletes another machine's chunks.

## Set up a machine

1. Create `~/.config/mem0/recall.env`. Never commit this file.

   ```
   MEM0_USER_ID=<the same user id on every machine>
   # Optional:
   # MEM0_BASE_URL=http://localhost:18888
   # MEM0_API_KEY=<only when no local proxy adds the key>
   # MEM0_MIRROR_MACHINE=<name for this machine; default is the short hostname>
   # MEM0_RECALL_TOP_K=5
   # MEM0_RECALL_MIN_SCORE=0.55
   ```

2. Check the connection. This must print matching memories, not nothing:

   ```
   echo '{"prompt":"<a question about something stored in Mem0>"}' | python3 "<plugin root>/scripts/recall.py"
   ```

3. Approve the plugin hook in Codex. Codex skips new hooks until they are trusted.

4. If the same recall hook is also in `~/.codex/hooks.json`, remove that entry, so the memories are not added twice.

## Mirror local Codex memory

Run `python3 "<plugin root>/scripts/mirror_codex_memory.py" --dry-run` first and show the counts. Then run it without `--dry-run`. A second run must report `added=0 deleted=0`. The script skips chunks that look like secrets and prints only the rule name and section.

Before the first write from a new machine, check that `MEM0_USER_ID` is the shared one. A wrong user id writes the mirror where no other machine searches.
