---
name: mem0-memory
description: Search, save, or fix the user's long-term memory in their self-hosted Mem0, and set up or check the Mem0 memory plugin. Use when the user says "remember this", asks what you know about them or a past decision, corrects a fact you got from memory, asks to connect this machine to Mem0, or asks to mirror (sync) local Codex memory into Mem0.
---

# Mem0 memory

Mem0 holds the user's memory for every machine and every harness (Codex and Claude Code). The plugin has three parts:

- A `UserPromptSubmit` hook (`scripts/recall.py`). On every prompt it searches Mem0 and adds up to 5 matching memories (score 0.55 or higher) to the context. It prints nothing on any error, so a down server never blocks a prompt.
- The `mem0` MCP server (`https://mcp.iamdanieel.com/mem0/mcp`). Use its tools to search, save, and fix memories during a task.
- A mirror script (`scripts/mirror_codex_memory.py`). It copies local Codex memory into Mem0. Codex only.

## Use memory during a task

The hook already added the best matches for this prompt. Search again only when the task needs something the hook did not show.

| Need | Tool | Notes |
|---|---|---|
| Find what you know about a topic | `search_memories` | Pass a short `query` in the words the memory would use. `top_k` defaults to 10. |
| Save a new fact | `add_memory` | Pass one fact as `text`. Keep `infer` true, so Mem0 removes duplicates. |
| Fix a wrong fact | `search_memories`, then `update_memory` | Update the old record by `memory_id`. Do not add a second record that conflicts with it. |
| Remove a fact | `delete_memory` | Only when the user asks. The delete is permanent, so name the record to the user first. |
| See everything in a scope | `list_memories` | Use for audits, not for answering a question. |

The full tool name depends on where the server is registered. In Claude Code it is `mcp__plugin_mem0-memory_mem0__<tool>` from this plugin, or `mcp__mem0__<tool>` when the user config already has a `mem0` server with the same URL (Claude Code then loads only that one). In Codex the tools come from the user's own MCP config, if one is set up.

Rules:

- **Save only what the user would want on another machine.** Save stable preferences, decisions and their reasons, and facts about people and projects. Do not save task progress, file contents, or anything that one `git log` can tell.
- **Never save secrets.** Do not save API keys, tokens, passwords, or personal data that the user did not ask you to keep.
- **The user's words win.** A memory can be out of date. If it conflicts with what the user says now, follow the user and offer to update the memory.
- **Leave the scope alone.** The server already uses the shared `user_id`. Do not pass `user_id` unless the user asks for a different scope.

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

   The hook calls the Mem0 REST API. It cannot use the MCP server's OAuth sign-in. On a machine without the local proxy at `localhost:18888`, set `MEM0_BASE_URL` to a REST endpoint and set `MEM0_API_KEY`.

2. Check the hook. This must print matching memories, not nothing:

   ```
   echo '{"prompt":"<a question about something stored in Mem0>"}' | python3 "<plugin root>/scripts/recall.py"
   ```

3. Finish the harness steps below.

### Claude Code

1. Install from GitHub:

   ```
   claude plugin marketplace add khun84/dstack
   claude plugin install mem0-memory@dstack --scope user
   ```

2. Start a new session. Run `/mcp`, pick the `mem0` server, and sign in.
3. If the user config already has a `mem0` server with the same URL (`claude mcp get mem0`), Claude Code uses that one and skips the plugin copy, so the tools load once. Nothing needs to change.

### Codex

1. Add the marketplace with `codex plugin marketplace add khun84/dstack`, then install **Mem0 memory** from the Codex plugin list.
2. Approve the plugin hook in Codex. Codex skips new hooks until they are trusted.
3. If the same recall hook is also in `~/.codex/hooks.json`, remove that entry, so the memories are not added twice.

## Mirror local Codex memory

Run `python3 "<plugin root>/scripts/mirror_codex_memory.py" --dry-run` first and show the counts. Then run it without `--dry-run`. A second run must report `added=0 deleted=0`. The script skips chunks that look like secrets and prints only the rule name and section.

Before the first write from a new machine, check that `MEM0_USER_ID` is the shared one. A wrong user id writes the mirror where no other machine searches.

The mirror reads only `~/.codex/memories`. Claude Code memory files are not mirrored.
