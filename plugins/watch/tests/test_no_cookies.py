"""--no-cookies, checked on every yt-dlp command that watch.py starts."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import config
import download
import gemini
import watch

URL = 'https://video.example/1'
FILE = {'WATCH_COOKIES_FILE': '/saved/jar.txt'}
BROWSER = {'WATCH_COOKIES_FROM_BROWSER': 'firefox:saved'}
COOKIE_FLAGS = {'--cookies', '--cookies-from-browser', '--no-cookies', '--no-cookies-from-browser'}


@pytest.fixture
def commands(monkeypatch, static_clip):
    """Replace the yt-dlp process and return the list of commands it received."""
    seen = []

    def run_text(cmd, **kwargs):
        seen.append(cmd)
        directory = Path(cmd[cmd.index('-o') + 1]).parent
        if '--write-info-json' in cmd:
            (directory / 'video.info.json').write_text(json.dumps(
                {'title': 'talk', 'duration': 3, 'language': 'en', 'subtitles': {'en': [{'ext': 'vtt'}]}}))
        if '--write-subs' in cmd:
            (directory / 'video.en.vtt').write_text('WEBVTT\n\n00:01.000 --> 00:02.000\nhello\n')
        if '--skip-download' not in cmd:
            media = directory / 'video.mp4'
            shutil.copy(static_clip, media)
            Path(cmd[cmd.index('--print-to-file') + 2]).write_text(json.dumps(str(media)) + '\n')
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(download, 'run_text', run_text)
    return seen


def cookie_options(cmd):
    """Return the cookie flags of one command, with the value of each flag that takes one."""
    return [(arg, cmd[i + 1]) if not arg.startswith('--no-') else arg for i, arg in enumerate(cmd) if arg in COOKIE_FLAGS]


def run(monkeypatch, tmp_path, *flags):
    monkeypatch.setattr(sys, 'argv', ['watch', URL, '--out-dir', str(tmp_path / 'out'), *flags])
    return watch.main()


def stage(cmd):
    if '--skip-download' not in cmd:
        return 'media'
    return 'captions' if '--write-subs' in cmd else 'metadata'


@pytest.mark.parametrize('saved', [FILE, BROWSER, {**FILE, **BROWSER}], ids=['file', 'browser', 'both'])
def test_flag_overrides_saved_cookies_on_every_request(monkeypatch, tmp_path, commands, saved):
    config.write_settings(saved)
    assert run(monkeypatch, tmp_path, '--no-cookies') == 0
    assert [stage(cmd) for cmd in commands] == ['metadata', 'captions', 'media']
    assert [cookie_options(cmd) for cmd in commands] == [['--no-cookies', '--no-cookies-from-browser']] * 3


@pytest.mark.parametrize('saved,expected', [
    (FILE, ['--no-cookies-from-browser', ('--cookies', str(Path('/saved/jar.txt').resolve()))]),
    (BROWSER, ['--no-cookies', ('--cookies-from-browser', 'firefox:saved')]),
    ({}, []),
], ids=['file', 'browser', 'none'])
def test_without_the_flag_saved_cookies_are_used(monkeypatch, tmp_path, commands, saved, expected):
    config.write_settings(saved)
    assert run(monkeypatch, tmp_path) == 0
    assert [stage(cmd) for cmd in commands] == ['metadata', 'captions', 'media']
    assert [cookie_options(cmd) for cmd in commands] == [expected] * 3


@pytest.mark.parametrize('flags,expected', [
    (['--no-cookies'], ['--no-cookies', '--no-cookies-from-browser']),
    ([], ['--no-cookies', ('--cookies-from-browser', 'firefox:saved')]),
], ids=['flag', 'no flag'])
def test_gemini_download_follows_the_flag(monkeypatch, tmp_path, commands, flags, expected):
    config.write_settings({**BROWSER, 'GEMINI_API_KEY': 'unit-key'})
    monkeypatch.setattr(gemini, 'upload_file', lambda path, key, **kw: {'name': 'files/a', 'uri': 'u', 'mime_type': 'video/mp4'})
    monkeypatch.setattr(gemini, 'ask', lambda video, question, **kw: {'text': 'ok', 'model': 'm', 'processing': 'p', 'total_tokens': 1})
    monkeypatch.setattr(gemini, 'delete_file', lambda name, key: None)
    assert run(monkeypatch, tmp_path, '--engine', 'gemini', *flags) == 0
    assert [stage(cmd) for cmd in commands] == ['media']
    assert cookie_options(commands[0]) == expected


@pytest.mark.parametrize('other', [['--cookies', 'jar.txt'], ['--cookies-from-browser', 'firefox']])
def test_flag_conflicts_with_the_other_cookie_options(monkeypatch, tmp_path, capsys, commands, other):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, tmp_path, '--no-cookies', *other)
    assert exc.value.code == 2 and 'not allowed with argument' in capsys.readouterr().err
    assert commands == []
