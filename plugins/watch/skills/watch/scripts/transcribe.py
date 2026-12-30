#!/usr/bin/env python3
"""WebVTT parsing and shared transcript formatting."""
from __future__ import annotations

import html
import math
import re
import sys
from pathlib import Path

from runtime import configure_stdio

TIME = r'(?:[0-9]{2,}:)?[0-5][0-9]:[0-5][0-9][.,][0-9]{3}'
TIMING_RE = re.compile(rf'^\s*({TIME})\s+-->\s+({TIME})(?:\s+.*)?$')
TAG_RE = re.compile(r'<[^>]*>')


class Segments(list):
    """Internal metadata without changing the public segment dictionaries."""
    def __init__(self, values=(), *, gaps=None, no_speech=False):
        super().__init__(values)
        self.gaps = list(gaps or [])
        self.no_speech = no_speech


def normalize_segments(data: object) -> Segments:
    if not isinstance(data, dict) or not isinstance(data.get('segments'), list):
        raise ValueError('expected a JSON object with a segments array')
    out = Segments()
    previous = -1.0
    for segment in data['segments']:
        if not isinstance(segment, dict):
            raise ValueError('invalid segment')
        start, end, text = segment.get('start'), segment.get('end'), segment.get('text')
        if (not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                or isinstance(start, bool) or isinstance(end, bool)):
            raise ValueError('invalid segment timestamps')
        start, end = float(start), float(end)
        if (not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start
                or start < previous or not isinstance(text, str) or not text.strip()):
            raise ValueError('invalid segment timestamps or text')
        previous = start
        out.append({'start': round(start, 6), 'end': round(end, 6), 'text': text.strip()})
    out.no_speech = not out
    return out


def normalize_custom(data: object, duration: float) -> Segments:
    """Turn one response of the custom speech service into segments.

    Some services return only plain text, or one segment that covers the whole
    file. Neither carries a speech timestamp, so both become one untimed segment.

    Args:
      data: Decoded JSON body from ``whisper._post_whisper``. Used keys are
        ``"text"`` (``str``) and ``"segments"`` (a list of ``start``/``end``/
        ``text`` dicts).
      duration: Length in seconds of the audio file that was uploaded, from
        ``whisper.audio_duration``.

    Returns:
      One of three results. Two or more segments are returned timed, exactly as
      :func:`normalize_segments` does. Text without real timing is one segment
      ``{"start": 0.0, "end": duration, "text": ..., "timed": False}``, where
      start and end are the span of the audio file, not times of speech. Blank
      text is an empty list with ``no_speech`` set.

    Raises:
      ValueError: The body has neither text nor segments, or one of several
        segments is invalid.
    """
    if not isinstance(data, dict):
        raise ValueError('expected a JSON object')
    text, segments = data.get('text'), data.get('segments')
    if isinstance(segments, list):
        if len(segments) > 1:
            return normalize_segments(data)
        if not text:
            only = segments[0] if segments else {'text': ''}
            text = only.get('text') if isinstance(only, dict) else None
    if not isinstance(text, str):
        raise ValueError('expected text or a segments array')
    text = text.strip()
    if not text:
        return Segments(no_speech=True)
    return Segments([{'start': 0.0, 'end': round(duration, 2), 'text': text, 'timed': False}])


def _seconds(stamp: str) -> float:
    return sum(float(part) * 60 ** i for i, part in enumerate(reversed(stamp.replace(',', '.').split(':'))))


def parse_vtt(path: str) -> list[dict]:
    lines = Path(path).read_text(encoding='utf-8-sig').splitlines()
    segments = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r'^(NOTE(?:\s|$)|STYLE$|REGION$)', line):
            i += 1
            while i < len(lines) and lines[i] != '':
                i += 1
            continue
        match = TIMING_RE.match(line)
        if not match:
            i += 1
            continue
        start, end = map(_seconds, match.groups())
        display = line[match.end(2):].strip()
        i += 1
        payload = []
        while i < len(lines) and lines[i] != '':
            # Recover a missing blank separator without losing the next cue.
            if TIMING_RE.match(lines[i]):
                break
            payload.append(lines[i])
            i += 1
        text = ' '.join(html.unescape(TAG_RE.sub('', part)).strip() for part in payload).strip()
        if text and end >= start:
            segments.append({'start': start, 'end': end, 'text': text, '_display': display})
    return [{k: s[k] for k in ('start', 'end', 'text')} for s in _dedupe(segments)]


def _dedupe(segments: list[dict]) -> list[dict]:
    """Collapse only overlapping same-display duplicates; preserve repeated speech."""
    out = []
    for seg in segments:
        if out and seg['start'] < out[-1]['end'] and seg.get('_display') == out[-1].get('_display'):
            previous = out[-1]
            if seg['text'] == previous['text'] or seg['text'].startswith(previous['text'] + ' '):
                previous['text'] = seg['text']
                previous['end'] = max(previous['end'], seg['end'])
                continue
        out.append(dict(seg))
    return out


def filter_range(segments: list[dict], start_seconds: float | None, end_seconds: float | None) -> list[dict]:
    if start_seconds is None and end_seconds is None:
        return segments
    lo = start_seconds if start_seconds is not None else float('-inf')
    hi = end_seconds if end_seconds is not None else float('inf')
    return [seg for seg in segments if seg['end'] >= lo and seg['start'] <= hi]


def format_transcript(segments: list[dict]) -> str:
    """Render segments as transcript lines for the report.

    Args:
      segments: ``{"start", "end", "text"}`` dicts with times in source seconds.
        ``"timed": False`` marks text whose start and end are only the span of
        the uploaded audio; a missing key means the times are real.

    Returns:
      One ``[MM:SS] text`` line per timed segment. An untimed segment gets a
      line with its audio span that says it has no speech timestamps, then its
      text on the next line. Empty string for no segments.
    """
    def stamp(seconds):
        return f'{int(seconds) // 60:02d}:{int(seconds) % 60:02d}'
    return '\n'.join(
        f"[{stamp(s['start'])}] {s['text']}" if s.get('timed', True) else
        f"Audio span {stamp(s['start'])} → {stamp(s['end'])}, no speech timestamps:\n{s['text']}"
        for s in segments)


if __name__ == '__main__':
    configure_stdio()
    if len(sys.argv) != 2:
        raise SystemExit('usage: transcribe.py <vtt-path>')
    print(format_transcript(parse_vtt(sys.argv[1])))
