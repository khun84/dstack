#!/usr/bin/env python3
"""Shared configuration: literal dotenv values, explicit precedence, atomic writes."""
from __future__ import annotations

import math
import os
import re
import tempfile
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

CONFIG_DIR = Path.home() / '.config' / 'watch'
CONFIG_FILE = CONFIG_DIR / '.env'
DEFAULT_DETAIL = 'balanced'
DETAILS = {'transcript', 'efficient', 'balanced', 'token-burner'}
BACKENDS = {'auto', 'groq', 'openai', 'whisperx', 'custom', 'none'}
ENGINES = {'auto', 'gemini', 'local'}
DEFAULT_GEMINI_MODEL = 'gemini-3.7-flash'


class ConfigError(ValueError):
    """A safe diagnostic that never includes a configuration value."""


def read_env_text(path: Path) -> str:
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return ''
    except OSError:
        raise ConfigError(f'Cannot read config {path}; check file permissions.') from None
    try:
        text = data.decode('utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
        if '\x00' in text:
            raise UnicodeError()
        return text
    except UnicodeError:
        raise ConfigError(f'Cannot decode config {path}; save it as UTF-8 (or BOM-marked UTF-16).') from None


def parse_env(text: str, path: Path) -> dict[str, str]:
    """Last assignment wins. No expansion or escape interpretation (Windows paths work)."""
    values = {}
    for number, line in enumerate(text.splitlines(), 1):
        raw = line.strip()
        if not raw or raw.startswith('#') or '=' not in raw:
            continue
        key, value = raw.split('=', 1)
        key, value = key.strip(), value.strip()
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', key):
            continue
        if value.startswith(('"', "'")):
            close = value.find(value[0], 1)
            if close < 0 or (value[close + 1:].strip() and not value[close + 1:].strip().startswith('#')):
                raise ConfigError(f'Malformed quoted value in {path}, line {number}; fix the quotes.')
            value = value[1:close]
        else:
            value = re.split(r'\s+#', value, maxsplit=1)[0].rstrip()
        values[key] = value
    return values


def read_env_file(path: Path | None = None) -> dict[str, str]:
    path = CONFIG_FILE if path is None else path
    return parse_env(read_env_text(path), path)


def write_settings(values: dict[str, str], path: Path | None = None) -> None:
    """Replace all assignments for these keys, preserving other lines and comments."""
    path = CONFIG_FILE if path is None else path
    text = read_env_text(path)
    parse_env(text, path)  # Never overwrite unreadable or malformed configuration.
    lines = []
    for line in text.splitlines():
        key = line.partition('=')[0].strip()
        if key not in values:
            lines.append(line)
    for key, value in values.items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*', key) or any(c in value for c in '\r\n'):
            raise ConfigError('Invalid configuration assignment.')
        quote = '"' if '"' not in value else "'"
        if quote in value:
            raise ConfigError('Configuration values cannot contain both kinds of quotes.')
        lines.append(f'{key}={quote}{value}{quote}')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.watch-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write('\n'.join(lines) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def load_api_key(preferred: str | None = None) -> tuple[str | None, str | None]:
    candidates = [('groq', 'GROQ_API_KEY'), ('openai', 'OPENAI_API_KEY')]
    for backend, name in candidates:
        if preferred is not None and backend != preferred:
            continue
        value = os.environ.get(name, '').strip()
        if not value:
            for path in (CONFIG_FILE, Path.cwd() / '.env'):
                value = read_env_file(path).get(name, '').strip()
                if value:
                    break
        if value:
            return backend, value
    return None, None


def load_gemini_key() -> str | None:
    """Environment, then the user config, then a project .env; never logged."""
    value = os.environ.get('GEMINI_API_KEY', '').strip()
    if not value:
        for path in (CONFIG_FILE, Path.cwd() / '.env'):
            value = read_env_file(path).get('GEMINI_API_KEY', '').strip()
            if value:
                break
    return value or None


def _is_loopback(host: str) -> bool:
    """Tell whether a URL host always means this computer.

    Args:
      host: Lowercase host name or IP address without port or brackets, as
        ``urlsplit(url).hostname`` returns it.

    Returns:
      ``True`` for ``localhost``, ``127.0.0.0/8``, and ``::1``. No DNS lookup is
      made, so any other name is ``False`` even if it resolves to this computer.
    """
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host == 'localhost'


def load_asr() -> tuple[str, str, str]:
    """Resolve and validate the settings of the custom speech service.

    Every value comes from the environment, then the user config file
    (``CONFIG_FILE``). The cwd ``.env`` is deliberately never read, unlike in
    :func:`load_api_key`: a project file must not redirect the user's audio.

    Returns:
      ``(endpoint, model, api_key)``: the full transcription URL
      (``WATCH_ASR_BASE_URL`` plus ``/audio/transcriptions``), the model name
      (``WATCH_ASR_MODEL``, spelled as that server expects), and the secret
      ``WATCH_ASR_API_KEY``. All three are non-empty.

    Raises:
      ConfigError: The URL, model, or key is missing, or the URL is neither https nor
        plain http to a loopback host. The message names the setting and never
        contains a value.
    """
    cfg = get_config(backend_override='custom')
    base = cfg['asr_base_url']
    key = os.environ.get('WATCH_ASR_API_KEY', '').strip() or read_env_file().get('WATCH_ASR_API_KEY', '').strip()
    missing = [name for name, value in (('WATCH_ASR_BASE_URL', base), ('WATCH_ASR_MODEL', cfg['asr_model']),
                                   ('WATCH_ASR_API_KEY', key)) if not value]
    if missing:
        raise ConfigError(f"The custom backend needs {' and '.join(missing)} in the environment or {CONFIG_FILE}.")
    try:
        parts = urlsplit(base)
        host, _ = parts.hostname, parts.port  # Reading .port rejects an invalid port.
    except ValueError:
        host = None
    if not host or not (parts.scheme == 'https' or (parts.scheme == 'http' and _is_loopback(host))):
        raise ConfigError('WATCH_ASR_BASE_URL must be an https URL; plain http is allowed only for '
                          'a loopback host such as 127.0.0.1.')
    return base.rstrip('/') + '/audio/transcriptions', cfg['asr_model'], key


def resolve_engine(choice: str, has_key: bool) -> str:
    if choice not in ENGINES:
        raise ConfigError('WATCH_ENGINE must be auto, gemini, or local.')
    if choice == 'gemini' and not has_key:
        raise ConfigError('The gemini engine needs GEMINI_API_KEY in the environment or '
                          f'{CONFIG_FILE}. Add it, or rerun with --engine local.')
    return 'gemini' if choice == 'gemini' or (choice == 'auto' and has_key) else 'local'


def get_config(*, backend_override: str | None = None) -> dict:
    """Resolve every watch setting except API keys.

    Args:
      backend_override: Speech backend chosen for this run, one of ``BACKENDS``.
        ``None`` uses ``WATCH_WHISPER_BACKEND``, then ``'auto'``.

    Returns:
      Setting names mapped to values, read from the environment, then
      ``CONFIG_FILE``, then defaults; never from the cwd ``.env``. Values are
      ``str``, except ``gemini_timeout``, a ``float`` in seconds. Optional
      settings that are not set are ``''``. ``asr_base_url`` is not validated
      here; use :func:`load_asr` for a value that is safe to call.

    Raises:
      ConfigError: The config file is unreadable, or the backend, engine, or
        Gemini timeout is invalid.
    """
    file_values = read_env_file()
    def setting(name, default=''):
        return os.environ.get(name, file_values.get(name, default)).strip()
    detail = setting('WATCH_DETAIL', DEFAULT_DETAIL)
    backend = backend_override if backend_override is not None else setting('WATCH_WHISPER_BACKEND', 'auto')
    if backend not in BACKENDS:
        raise ConfigError('WATCH_WHISPER_BACKEND must be auto, groq, openai, whisperx, custom, or none.')
    engine = setting('WATCH_ENGINE', 'auto')
    if engine not in ENGINES:
        raise ConfigError('WATCH_ENGINE must be auto, gemini, or local.')
    return {
        'detail': detail if detail in DETAILS else DEFAULT_DETAIL,
        'config_file': str(CONFIG_FILE),
        'whisper_backend': backend,
        'engine': engine,
        'gemini_model': setting('WATCH_GEMINI_MODEL', DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL,
        'gemini_timeout': positive_number(setting('WATCH_GEMINI_TIMEOUT', '600'), 'WATCH_GEMINI_TIMEOUT'),
        'sub_lang': setting('WATCH_SUB_LANG', 'auto'),
        'cookies_file': setting('WATCH_COOKIES_FILE'),
        'cookies_from_browser': setting('WATCH_COOKIES_FROM_BROWSER'),
        'whisperx_bin': setting('WATCH_WHISPERX_BIN'),
        'whisperx_model': setting('WATCH_WHISPERX_MODEL', 'small'),
        'whisperx_device': setting('WATCH_WHISPERX_DEVICE', 'cpu'),
        'whisperx_compute_type': setting('WATCH_WHISPERX_COMPUTE_TYPE', 'int8'),
        'whisperx_batch_size': setting('WATCH_WHISPERX_BATCH_SIZE', '8'),
        'whisperx_language': setting('WATCH_WHISPERX_LANGUAGE'),
        'whisperx_timeout': setting('WATCH_WHISPERX_TIMEOUT'),
        'asr_base_url': setting('WATCH_ASR_BASE_URL'),
        'asr_model': setting('WATCH_ASR_MODEL'),
    }


def positive_number(value, name: str) -> float:
    try:
        number = float(value)
        if not math.isfinite(number) or number <= 0:
            raise ValueError()
        return number
    except (TypeError, ValueError):
        raise ConfigError(f'{name} must be a finite positive number.') from None


def frame_cap(detail: str) -> int | None:
    return {'efficient': 50, 'balanced': 100, 'token-burner': None, 'transcript': None}.get(detail, 100)
