"""the custom service backend, driven through watch.py, whisper.py, and setup.py with a fake HTTP layer."""
from __future__ import annotations

import http.server
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import config
import download
import setup
import watch
import whisper

BASE = 'http://127.0.0.1:9/v1'
ENDPOINT = BASE + '/audio/transcriptions'
KEY = 'unit-asr'
MODEL = 'unit-model'
SCRIPTS = Path(watch.__file__).parent
TEXT_ONLY = {'text': 'hello from custom', 'usage': {'type': 'duration', 'seconds': 30}}
GROQ_BODY = {'segments': [{'start': 1, 'end': 2, 'text': 'hello from groq'}]}


class FakeHttp:
    """Stands in for ``urlopen`` and records every upload.

    ``reply`` maps an uploaded file name to ``(status, body bytes)`` or to an
    exception to raise. ``calls`` holds one dict per request: ``url``, ``auth``,
    ``file``, and ``fields`` (form field name to value).
    """

    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def __call__(self, request, timeout=None, context=None):
        name = re.search(rb'filename="([^"]+)"', request.data).group(1).decode()
        fields = dict(re.findall(r'name="(\w+)"\r\n\r\n([^\r]*)\r\n', request.data.decode('latin-1')))
        self.calls.append({'url': request.full_url, 'auth': request.get_header('Authorization'),
                           'file': name, 'fields': fields})
        result = self.reply(name)
        if isinstance(result, Exception):
            raise result
        status, body = result
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, 'error', {}, io.BytesIO(body))
        return io.BytesIO(body)

    @property
    def urls(self):
        return {call['url'] for call in self.calls}


@pytest.fixture
def fake_http(monkeypatch):
    def install(reply):
        if isinstance(reply, dict):
            body = json.dumps(reply).encode()
            fake = FakeHttp(lambda name: (200, body))
        else:
            fake = FakeHttp(reply)
        monkeypatch.setattr(whisper, 'urlopen', fake)
        monkeypatch.setattr(whisper.time, 'sleep', lambda seconds: None)
        return fake
    return install


@pytest.fixture
def asr_env(monkeypatch):
    monkeypatch.setenv('WATCH_ASR_BASE_URL', BASE)
    monkeypatch.setenv('WATCH_ASR_API_KEY', KEY)
    monkeypatch.setenv('WATCH_ASR_MODEL', MODEL)


@pytest.fixture
def other_keys(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'unit-groq')
    monkeypatch.setenv('OPENAI_API_KEY', 'unit-openai')


@pytest.fixture(scope='session')
def talk(tmp_path_factory):
    """A 30-second video with a tone as its audio track."""
    path = tmp_path_factory.mktemp('talk') / 'talk.mp4'
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y',
                    '-f', 'lavfi', '-t', '30', '-i', 'color=c=blue:s=160x120:r=5',
                    '-f', 'lavfi', '-t', '30', '-i', 'sine=frequency=440:sample_rate=16000',
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(path)], check=True)
    return path


@pytest.fixture
def run_watch(monkeypatch, capsys, tmp_path):
    """Run ``watch.main`` at transcript detail; returns (exit code, stdout, stderr)."""
    def run(source, *flags):
        monkeypatch.setattr(sys, 'argv', ['watch', str(source), '--detail', 'transcript',
                                          '--out-dir', str(tmp_path / 'out'), *flags])
        code = watch.main()
        captured = capsys.readouterr()
        return code, captured.out, captured.err
    return run


def raw_files(tmp_path):
    return sorted((tmp_path / 'out').glob('watch-*/asr-raw/*.json'))


def test_text_only_response_is_reported_without_a_timestamp(asr_env, fake_http, talk, run_watch):
    fake = fake_http(TEXT_ONLY)
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 0
    assert 'Audio span 00:00 → 00:30, no speech timestamps:\nhello from custom' in out
    assert 'There are no speech timestamps' in out
    assert 'could not be cut' not in out
    assert not re.search(r'\[\d\d:\d\d\]', out)
    assert f'via custom ({MODEL})' in out
    [call] = fake.calls
    assert call['url'] == ENDPOINT and call['auth'] == f'Bearer {KEY}'
    assert call['fields'] == {'model': MODEL, 'response_format': 'json'}


def test_one_whole_clip_segment_is_not_a_timestamp(asr_env, fake_http, talk, tmp_path):
    fake_http({'text': 'whole clip', 'segments': [{'start': 0.0, 'end': 30.0, 'text': 'whole clip'}]})
    segments, backend = whisper.transcribe_video(str(talk), tmp_path / 'audio.mp3', backend='custom')
    assert backend == 'custom'
    [segment] = segments
    assert segment['text'] == 'whole clip' and segment['timed'] is False
    assert segment['start'] == 0.0 and segment['end'] == pytest.approx(30, abs=0.3)


def test_several_segments_keep_their_timestamps(asr_env, fake_http, talk, run_watch):
    fake_http({'text': 'one two', 'segments': [{'start': 1, 'end': 4, 'text': 'one'}, {'start': 12, 'end': 14, 'text': 'two'}]})
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 0
    assert '[00:01] one\n[00:12] two' in out and 'no speech timestamps' not in out


@pytest.mark.parametrize('body', [{'text': ''}, {'text': ' \n '}, {'text': '', 'segments': []}])
def test_blank_text_means_no_speech(asr_env, fake_http, talk, run_watch, body):
    fake_http(body)
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 0
    assert '- **Transcript:** no speech' in out and 'Unavailable evidence' not in out


@pytest.mark.parametrize('body', [{'usage': {'seconds': 30}}, {'text': None}, {'text': 5}, {'segments': [{'start': 0, 'end': 30}]}])
def test_body_without_text_or_segments_is_an_error(asr_env, fake_http, talk, run_watch, body):
    fake_http(body)
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 1
    assert 'Speech service returned a malformed response' in out and '- **Transcript:** failed' in out
    assert '- **Raw speech responses:**' in out


def test_unknown_model_reports_the_404_once(asr_env, other_keys, fake_http, talk, run_watch, monkeypatch):
    monkeypatch.setenv('WATCH_ASR_MODEL', 'custom/nope')
    fake = fake_http(lambda name: (404, b'{"error": {"message": "model not found"}}'))
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 1
    assert 'Speech service request failed' in out and '404' in out and 'model not found' in out
    assert len(fake.calls) == 1 and fake.calls[0]['fields']['model'] == 'custom/nope'
    assert fake.urls == {ENDPOINT}


@pytest.mark.parametrize('failure', [
    lambda name: urllib.error.URLError('connection refused'),
    lambda name: (503, b'busy'),
    lambda name: (200, json.dumps({'text': ''}).encode()),
])
def test_no_other_provider_is_called_when_custom_gives_nothing(asr_env, other_keys, fake_http, talk, run_watch, failure):
    fake = fake_http(failure)
    _, out, _ = run_watch(talk, '--whisper', 'custom')
    assert fake.urls == {ENDPOINT}
    assert {call['auth'] for call in fake.calls} == {f'Bearer {KEY}'}
    assert 'hello' not in out


def test_network_failure_is_reported_after_retries(asr_env, fake_http, talk, run_watch):
    fake = fake_http(lambda name: urllib.error.URLError('connection refused'))
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 1 and len(fake.calls) == whisper.MAX_ATTEMPTS
    assert 'Speech service request failed after 4 attempts' in out and 'connection refused' in out


@pytest.mark.parametrize('present,named', [('WATCH_ASR_BASE_URL', 'WATCH_ASR_API_KEY'), ('WATCH_ASR_API_KEY', 'WATCH_ASR_BASE_URL')])
def test_missing_setting_is_named_and_nothing_is_called(monkeypatch, other_keys, fake_http, talk, run_watch, present, named):
    fake = fake_http(TEXT_ONLY)
    monkeypatch.setenv(present, BASE if present == 'WATCH_ASR_BASE_URL' else KEY)
    with pytest.raises(config.ConfigError, match=named) as exc:
        run_watch(talk, '--whisper', 'custom')
    assert present not in str(exc.value)
    monkeypatch.setenv('WATCH_WHISPER_BACKEND', 'custom')
    code, out, _ = run_watch(talk)
    assert code == 1 and named in out
    assert fake.calls == []


def test_auto_uses_groq_and_never_custom(asr_env, fake_http, talk, run_watch, monkeypatch):
    fake = fake_http(GROQ_BODY)
    code, out, _ = run_watch(talk)
    assert 'unavailable: no matching API key for auto' in out
    assert fake.calls == []
    monkeypatch.setenv('GROQ_API_KEY', 'unit-groq')
    code, out, _ = run_watch(talk)
    assert code == 0 and '[00:01] hello from groq' in out
    assert fake.urls == {whisper.GROQ_ENDPOINT}
    assert fake.calls[0]['fields'] == {'model': whisper.GROQ_MODEL, 'response_format': 'verbose_json', 'temperature': '0'}
    assert 'Raw speech responses' not in out


def test_saved_backend_selects_custom(asr_env, other_keys, fake_http, talk, run_watch, monkeypatch):
    monkeypatch.setenv('WATCH_WHISPER_BACKEND', 'custom')
    fake = fake_http(TEXT_ONLY)
    _, out, _ = run_watch(talk)
    assert 'hello from custom' in out and fake.urls == {ENDPOINT}


def test_settings_come_from_the_user_file_but_never_the_project_file(fake_http, talk, run_watch, monkeypatch):
    Path('.env').write_text('WATCH_ASR_BASE_URL=https://project.example/v1\nWATCH_ASR_MODEL=project-model\nWATCH_ASR_API_KEY=unit-project\n')
    fake = fake_http(TEXT_ONLY)
    with pytest.raises(config.ConfigError, match='WATCH_ASR_BASE_URL and WATCH_ASR_MODEL and WATCH_ASR_API_KEY'):
        run_watch(talk, '--whisper', 'custom')
    config.write_settings({'WATCH_ASR_BASE_URL': 'https://user.example/v1/', 'WATCH_ASR_MODEL': 'user-model', 'WATCH_ASR_API_KEY': 'unit-user'})
    code, _, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 0
    [call] = fake.calls
    assert call['url'] == 'https://user.example/v1/audio/transcriptions'
    assert call['auth'] == 'Bearer unit-user' and call['fields']['model'] == 'user-model'


@pytest.mark.parametrize('url', ['http://asr.example/v1', 'http://192.168.1.5/v1', 'http://localhost.example/v1',
                                 'http://127.0.0.1.example/v1', 'http://127.0.0.1@asr.example/v1',
                                 'ftp://127.0.0.1/v1', '127.0.0.1:3000/v1', 'https://', 'https://host:port/v1'])
def test_unsafe_url_is_refused_without_echoing_it(monkeypatch, asr_env, url):
    monkeypatch.setenv('WATCH_ASR_BASE_URL', url)
    with pytest.raises(config.ConfigError, match='https') as exc:
        config.load_asr()
    assert url not in str(exc.value) and KEY not in str(exc.value)


@pytest.mark.parametrize('url', ['https://asr.example/v1', 'http://127.0.0.1:3000/v1', 'http://localhost/v1', 'http://[::1]:3000/v1'])
def test_https_and_loopback_urls_are_allowed(monkeypatch, asr_env, url):
    monkeypatch.setenv('WATCH_ASR_BASE_URL', url)
    assert config.load_asr() == (url + '/audio/transcriptions', MODEL, KEY)


@pytest.fixture
def small_uploads(monkeypatch):
    """Lower the upload limit so the 30-second talk is sent as three chunks."""
    monkeypatch.setattr(whisper, 'MAX_UPLOAD_BYTES', 150_000)


def test_each_chunk_keeps_its_own_audio_span(asr_env, small_uploads, fake_http, talk, tmp_path):
    fake_http(lambda name: (200, json.dumps({'text': name}).encode()))
    segments, _ = whisper.transcribe_video(str(talk), tmp_path / 'audio.mp3', backend='custom')
    assert [s['text'] for s in segments] == ['chunk_000.mp3', 'chunk_001.mp3', 'chunk_002.mp3']
    assert [s['timed'] for s in segments] == [False] * 3
    assert [s['start'] for s in segments] == pytest.approx([0, 10, 20], abs=0.2)
    assert [s['end'] for s in segments] == pytest.approx([10, 20, 30], abs=0.3)


def test_failed_chunk_is_a_reported_gap(asr_env, other_keys, small_uploads, fake_http, talk, run_watch, tmp_path):
    def reply(name):
        return (404, b'gone') if name == 'chunk_001.mp3' else (200, json.dumps({'text': f'said in {name}'}).encode())
    fake = fake_http(reply)
    code, out, _ = run_watch(talk, '--whisper', 'custom')
    assert code == 0
    assert 'partial; missing intervals:\n  - 00:10 → 00:20' in out
    assert 'said in chunk_000.mp3' in out and 'said in chunk_002.mp3' in out
    assert [path.name for path in raw_files(tmp_path)] == ['chunk_000.json', 'chunk_002.json']
    assert fake.urls == {ENDPOINT}


def test_focus_range_says_the_text_was_not_cut(asr_env, fake_http, talk, run_watch):
    fake_http(TEXT_ONLY)
    code, out, _ = run_watch(talk, '--whisper', 'custom', '--start', '10', '--end', '20')
    assert code == 0
    assert 'could not be cut to 00:10 → 00:20' in out and 'hello from custom' in out
    assert 'Filtered to' not in out and 'in range' not in out


def test_focus_range_still_cuts_timed_text(asr_env, fake_http, talk, run_watch):
    fake_http({'segments': [{'start': 1, 'end': 4, 'text': 'early'}, {'start': 12, 'end': 14, 'text': 'inside'}]})
    _, out, _ = run_watch(talk, '--whisper', 'custom', '--start', '10', '--end', '20')
    assert '[00:12] inside' in out and 'early' not in out and 'Filtered to 00:10 → 00:20' in out


def test_raw_response_is_saved_unchanged_and_without_the_key(asr_env, fake_http, talk, run_watch, tmp_path):
    body = '{ "text":"孩子各 50%",\n "usage": {"seconds": 30} }\n'.encode()
    fake_http(lambda name: (200, body))
    _, out, err = run_watch(talk, '--whisper', 'custom')
    [raw] = raw_files(tmp_path)
    assert raw.name == 'audio.json' and raw.read_bytes() == body
    assert f'`{raw.resolve()}`' in out
    written = [path for path in (tmp_path / 'out').rglob('*') if path.is_file()]
    assert written and all(KEY.encode() not in path.read_bytes() for path in written)
    assert KEY not in out + err


def test_key_repeated_by_the_server_is_removed_from_the_error(asr_env, fake_http, talk, run_watch):
    fake_http(lambda name: (401, f'bad key {KEY} for this account'.encode()))
    code, out, err = run_watch(talk, '--whisper', 'custom')
    assert code == 1 and 'bad key [key] for this account' in out
    assert KEY not in out + err


def test_key_is_not_sent_to_a_redirect_target(monkeypatch, talk, tmp_path):
    seen = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self):
            self.rfile.read(int(self.headers.get('Content-Length') or 0))
            seen[self.path] = self.headers.get('Authorization')
            if self.path.startswith('/v1'):
                self.send_response(302)
                self.send_header('Location', '/elsewhere')
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"text": "moved"}')
        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv('NO_PROXY', '*')
    monkeypatch.setenv('WATCH_ASR_BASE_URL', f'http://127.0.0.1:{server.server_port}/v1')
    monkeypatch.setenv('WATCH_ASR_API_KEY', KEY)
    monkeypatch.setenv('WATCH_ASR_MODEL', MODEL)
    monkeypatch.setattr(whisper, 'urlopen', urllib.request.urlopen)
    try:
        whisper.transcribe_video(str(talk), tmp_path / 'audio.mp3', backend='custom')
    finally:
        server.shutdown()
        server.server_close()
    assert seen == {'/v1/audio/transcriptions': f'Bearer {KEY}', '/elsewhere': None}


@pytest.fixture
def captioned_url(monkeypatch, talk):
    """Replace the yt-dlp process with a site whose video has an English caption track."""
    def run_text(cmd, **kwargs):
        assert cmd[0] == 'yt-dlp'
        directory = Path(cmd[cmd.index('-o') + 1]).parent
        if '--skip-download' not in cmd:
            media = directory / 'video.mp4'
            shutil.copy(talk, media)
            Path(cmd[cmd.index('--print-to-file') + 2]).write_text(json.dumps(str(media)) + '\n')
        elif '--write-info-json' in cmd:
            (directory / 'video.info.json').write_text(json.dumps(
                {'title': 'A captioned talk', 'duration': 30, 'language': 'en', 'subtitles': {'en': [{'ext': 'vtt'}]}}))
        else:
            (directory / 'video.en.vtt').write_text('WEBVTT\n\n00:01.000 --> 00:02.000\nplatform caption\n')
        return subprocess.CompletedProcess(cmd, 0, '', '')
    monkeypatch.setattr(download, 'run_text', run_text)
    return 'https://video.example/1'


def test_no_captions_uses_custom_even_when_captions_exist(asr_env, fake_http, captioned_url, run_watch):
    fake = fake_http(TEXT_ONLY)
    code, out, _ = run_watch(captioned_url, '--whisper', 'custom', '--no-captions')
    assert code == 0
    assert 'hello from custom' in out and 'platform caption' not in out
    assert '- **Title:** A captioned talk' in out
    assert fake.urls == {ENDPOINT}


def test_captions_still_come_first_by_default(asr_env, fake_http, captioned_url, run_watch):
    fake = fake_http(TEXT_ONLY)
    code, out, _ = run_watch(captioned_url, '--whisper', 'custom')
    assert code == 0 and '[00:01] platform caption' in out
    assert fake.calls == []


def test_no_captions_conflicts_with_no_whisper(run_watch, talk, capsys):
    with pytest.raises(SystemExit) as exc:
        run_watch(talk, '--no-captions', '--no-whisper')
    assert exc.value.code == 2 and '--no-captions' in capsys.readouterr().err


@pytest.mark.parametrize('flags,env,named', [
    (['--backend', 'custom'], {}, 'WATCH_ASR_BASE_URL'),
    ([], {'WATCH_WHISPER_BACKEND': 'custom'}, 'WATCH_ASR_BASE_URL'),
    ([], {}, 'No Whisper API key'),
])
def test_whisper_command_selects_custom_by_flag_or_saved_backend(talk, tmp_path, flags, env, named):
    result = subprocess.run([sys.executable, str(SCRIPTS / 'whisper.py'), str(talk), str(tmp_path / 'audio.mp3'), *flags],
                            capture_output=True, encoding='utf-8', env={**os.environ, **env})
    assert result.returncode != 0 and named in result.stderr


def test_setup_saves_custom_and_asks_for_what_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(setup, '_check_binaries', lambda: [])
    monkeypatch.setattr(sys, 'argv', ['setup', '--backend', 'custom'])
    assert setup.main() == 3
    assert 'WATCH_ASR_BASE_URL and WATCH_ASR_MODEL and WATCH_ASR_API_KEY' in capsys.readouterr().err
    assert setup.is_first_run() and setup._status()['backend_ready'] is False
    config.write_settings({'WATCH_ASR_BASE_URL': BASE, 'WATCH_ASR_MODEL': MODEL, 'WATCH_ASR_API_KEY': KEY})
    assert setup.main() == 0
    status = setup._status()
    assert status['configured_backend'] == 'custom' and status['backend_ready'] is True
    assert not setup.is_first_run()
    assert KEY not in json.dumps(status) + ''.join(capsys.readouterr())


def test_model_name_has_no_default(monkeypatch, asr_env):
    assert config.load_asr()[1] == MODEL
    monkeypatch.delenv('WATCH_ASR_MODEL')
    with pytest.raises(config.ConfigError, match='needs WATCH_ASR_MODEL in'):
        config.load_asr()
