# dstack

An agent-agnostic plugin marketplace. One plugin folder carries skills, hooks, and scripts that work across coding agents. Each agent harness gets its own thin manifest next to the shared files.

**Current focus: Codex.** Every plugin ships for Codex first. Claude Code gets a plugin once it works outside Codex. Other harnesses come later, one at a time.

```
plugins/<name>/
  .codex-plugin/plugin.json     Codex manifest
  .claude-plugin/plugin.json    Claude Code manifest (when supported)
  skills/  hooks/  scripts/     shared by every harness
```

## Harness support

| Harness | Catalog | Plugin manifest | Status |
|---|---|---|---|
| Codex | `.agents/plugins/marketplace.json` | `.codex-plugin/plugin.json` | Supported |
| Claude Code | `.claude-plugin/marketplace.json` | `.claude-plugin/plugin.json` | Supported for `mem0-memory`, `break-down-problems`, and `watch` |
| Other agents (OpenCode, Cursor, Pi, ...) | | | Planned |

Shared code reads harness-specific inputs (session ID, plugin root, hook payload) at its edge, so the logic in between stays the same for every harness.

Scripts and hooks are Node.js (`.mjs`) with built-in modules only, no npm packages. Claude Code ships with Node, and plugins cannot install dependencies for you.

## Plugins

- `break-down-problems`. Help users understand a tangled work or personal problem with `$break-down-problems`. It selects first principles, 5 Whys, constraint layers, or leverage points, then suggests a concrete next step. Adapted from the Chinese “复杂问题分析包”; replies follow the user's language. It has no hooks, scripts, or external services. Codex and Claude Code.

- `model-routing`. Block model providers or models per chat with `$route`. A `spawn_agent` hook denies blocked models and names equal-strength models from `~/.agents/pstack-models.md`. Rules live in `~/.agents/model-routing/<chat id>.json`. Codex only.

- `plain-it`. Remind Codex to use plain English and check inline Git commit messages. It uses Python 3 and Git. If these hooks are already in your user hook config, remove the matching entries after you verify the plugin so each hook runs once.

- `mem0-memory`. Share memory across machines and harnesses through a self-hosted Mem0. A `UserPromptSubmit` hook adds matching memories to every prompt, and the skill tells the agent when to search and save memories with the `mem0` MCP tools. The plugin does not add the MCP server; add it once per machine. In Codex, `$mem0-memory` mirrors local Codex memory into Mem0, one mirror per machine. Settings live in `~/.config/mem0/recall.env`, outside the repo. It uses Python 3. Codex and Claude Code.

- `watch`. Give the agent a video link or file. `$watch` answers questions from frames and a transcript. `$video-summary` transcribes with ILMU ASR only, checks the key points, and makes a summary and one image. Settings live in `~/.config/watch/.env`, outside the repo; ILMU needs `WATCH_ILMU_BASE_URL` and `ILMU_API_KEY`. It uses Python 3, ffmpeg, and yt-dlp. Based on [claude-video](https://github.com/bradautomates/claude-video) by Bradley Bonanno, MIT; see `plugins/watch/UPSTREAM.md`. Codex and Claude Code.

## Add a plugin

1. Create `plugins/<name>/` with its shared files.
2. Add a manifest for each supported harness, for Codex `plugins/<name>/.codex-plugin/plugin.json` and for Claude Code `plugins/<name>/.claude-plugin/plugin.json`.
3. List it in each harness catalog, for Codex `.agents/plugins/marketplace.json` with `"path": "./plugins/<name>"`, and for Claude Code `.claude-plugin/marketplace.json` with `"source": "./plugins/<name>"`. Keep the version the same in the manifest and the catalog.
4. Run `node check.mjs`.

## Codex

### Register

Install from GitHub, then install plugins from the Codex plugin list:

```bash
codex plugin marketplace add khun84/dstack
```

To edit a plugin, register your clone instead. Add to `~/.codex/config.toml` (use the absolute path of your clone):

```toml
[marketplaces.dstack]
source_type = "local"
source = "/absolute/path/to/dstack"
```

### Edit loop

Codex installs a copy of each plugin into `~/.codex/plugins/cache/dstack/<name>/<version>/`. Editing this repo does not change the installed copy. After a change, bump `version` in both `plugin.json` and `marketplace.json`, run `node check.mjs`, reinstall, and restart Codex.

Hook commands find their own files through `${PLUGIN_ROOT}`. Codex also sets `PLUGIN_DATA` to a per-plugin data directory.

`check.mjs` checks the Codex catalog and, when it exists, the Claude Code catalog.

Run a plugin's tests with `node --test plugins/<name>/tests/*.test.mjs`.

## Claude Code

### Install

```bash
claude plugin marketplace add khun84/dstack
claude plugin install mem0-memory@dstack --scope user
```

Or in one step inside a session (Claude Code 2.1.275 or later): `/plugin install mem0-memory --marketplace khun84/dstack`.

To test a branch, add the marketplace with `khun84/dstack@<branch>`. To edit a plugin, add your clone's absolute path instead.

### Edit loop

Claude Code also installs a copy of each plugin. After a change, bump `version` in `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`, run `node check.mjs`, then run `claude plugin marketplace update dstack` and `claude plugin update <name>@dstack`, and start a new session.

Hook commands find their own files through `${CLAUDE_PLUGIN_ROOT}`. A plugin that runs on both harnesses keeps one hooks file per harness (for example `hooks/codex-hooks.json` and `hooks/claude-hooks.json`), because the root variable differs. Do not name either file `hooks/hooks.json`: both harnesses load that name on their own.
