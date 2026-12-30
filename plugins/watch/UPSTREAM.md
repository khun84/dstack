# Upstream

`skills/watch/`, `tests/`, and `LICENSE` come from claude-video by Bradley Bonanno.

- Source: https://github.com/bradautomates/claude-video
- Commit: `03ceb42f7fa2c4439aca01752118044baabffb8f`
- Version: 0.3.2
- License: MIT, see `LICENSE`

`skills/video-summary/` is not from upstream.

## Left out

- The Claude Code `SessionStart` hook (`hooks/`) and `tests/test_hook.py`, which only checks it.
- Release and packaging files: `.github/`, `dev-sync.sh`, `skills/watch/scripts/build-skill.sh`, `.gitattributes`, and `.skillignore`.
- Upstream's `README.md`, `CHANGELOG.md`, `AGENTS.md`, `CLAUDE.md`, `docs/`, marketplace catalogs, and plugin manifests.

## Local changes

- New speech backend `custom`, for any service with an OpenAI-style `/audio/transcriptions` API, in `config.py`, `whisper.py`, `transcribe.py`, `setup.py`, and `watch.py`. Text without real timing is marked `timed: False`, and the report prints it without a timestamp.
- New flag `watch.py --no-captions`.
- New flag `watch.py --no-cookies`, for a download without saved cookie settings or cookies from yt-dlp's own config.
- For every cloud speech backend, the key is not sent on a redirect and is removed from error text.
- `SKILL.md` documents the points above. Its `metadata.version` stays at the upstream version.
- `tests/test_custom_asr.py` and `tests/test_no_cookies.py` are new. The version test in `tests/test_packaging.py` compares the two plugin manifests with each other, and `SKILL.md` with this file, because this plugin has its own version.

## Test

In `plugins/watch`, with ffmpeg installed:

```bash
uvx --python 3.12 --with 'yt-dlp[default]' pytest -q -p no:cacheprovider
```
