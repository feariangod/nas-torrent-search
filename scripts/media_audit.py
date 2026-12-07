#!/usr/bin/env python3
"""Read-only local delivery audit. See references/media-delivery.md for the evidence contract."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess


MOVIES = {'.mkv', '.mp4', '.m4v', '.mov', '.webm', '.avi', '.ts', '.m2ts'}
SUBS = {'.srt', '.vtt', '.ass', '.ssa', '.sub', '.idx', '.sup'}
EP = re.compile(r'(?<![a-z0-9])S(\d{1,2})E(\d{1,3})((?:E\d{1,3})*|-(?:E)?\d{1,3})(?![a-z0-9]|-E?\d)', re.I)
TAG = re.compile(r'(?:\.(?:[a-z]{2,3}(?:-[a-z0-9]{2,8})*|forced|default|sdh|cc|hearingimpaired))*', re.I)
STAMP = r'(?:\d{2,}:)?[0-5]\d:[0-5]\d[,.]\d{3}'
TIMING = re.compile(rf'({STAMP})[ \t]+-->[ \t]+({STAMP})(?:[ \t]+.*)?')


def episodes(spec):
    nums = set()
    for part in spec.split(','):
        m = re.fullmatch(r'(\d{1,3})(?:-(\d{1,3}))?', part)
        if not m:
            raise ValueError('episodes: use 1-12 or 1,3-5')
        a, b = int(m[1]), int(m[2] or m[1])
        if not 1 <= a <= b:
            raise ValueError('invalid episode range')
        nums.update(range(a, b + 1))
    return nums


def from_name(stem, season):
    matches = list(EP.finditer(stem))
    if len(matches) != 1:
        return []
    s, e, tail = matches[0].groups()
    if int(s) != season:
        return []
    first = int(e)
    if tail.startswith('-'):
        return list(range(first, int(tail[1:].lstrip('eE')) + 1))
    return sorted({first, *map(int, re.findall(r'\d+', tail))})


def probe(path):
    # Restrict to standalone media containers and file I/O, not playlists or URLs.
    result = subprocess.run([
        'ffprobe', '-v', 'error', '-protocol_whitelist', 'file', '-format_whitelist',
        'matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts', '-count_packets',
        '-show_entries', 'format=duration:stream=index,codec_type,codec_name,width,height,'
        'channels,channel_layout,nb_read_packets:stream_tags=language:stream_disposition=default,forced,attached_pic',
        '-of', 'json', '-i', str(path.absolute())], stdin=subprocess.DEVNULL,
        capture_output=True, timeout=120)
    if result.returncode or result.stderr.strip():
        raise ValueError('ffprobe reported errors')
    return json.loads(result.stdout)


def seconds(stamp):
    total = 0.0
    for field in stamp.replace(',', '.').split(':'):
        total = total * 60 + float(field)
    return total


def sidecar(path, duration):
    """Look for a timed, nonempty UTF-8 cue, not just a plausible extension."""
    if path.suffix.lower() not in {'.srt', '.vtt'}:
        return 'manual_format'
    try:
        with path.open('rb') as f:
            raw = f.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return 'manual_size'
        text = raw.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    except (OSError, UnicodeError):
        return 'unreadable_or_encoding'
    blocks = re.split(r'\n[ \t]*\n', text.strip())
    if path.suffix.lower() == '.vtt':
        if not re.fullmatch(r'WEBVTT(?:[ \t].*)?', blocks[0].split('\n')[0]):
            return 'invalid_header'
        blocks = blocks[1:]
    for block in blocks:
        lines = block.split('\n')
        if path.suffix.lower() == '.vtt' and re.match(r'^(NOTE(?:\s|$)|STYLE$|REGION$)', lines[0]):
            continue
        for i in range(min(2, len(lines))):
            match = TIMING.fullmatch(lines[i])
            if not match:
                continue
            if i and path.suffix.lower() == '.srt' and not lines[0].strip().isdigit():
                continue
            a, b = map(seconds, match.groups())
            payload = re.sub(r'<[^>]*>|\{[^}]*\}', '', '\n'.join(lines[i+1:])).strip()
            if payload and a < b and duration > a:
                return 'timed_text'
    return 'no_usable_cue'


def positive(value):
    return str(value).isdigit() and int(value) > 0


def inventory(path, root, subs, required):
    row = {'path': path.relative_to(root).as_posix(), 'streams': [], 'issues': []}
    duration = 0
    try:
        row['bytes'] = path.stat().st_size
        data = probe(path)
        row['streams'] = data.get('streams', [])
        duration = float(data.get('format', {}).get('duration', 0))
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError('duration')
    except FileNotFoundError:
        row['issues'].append('ffprobe unavailable' if path.exists() else 'file disappeared')
    except subprocess.TimeoutExpired:
        row['issues'].append('ffprobe timeout')
    except (ValueError, OSError, TypeError):
        row['issues'].append('probe or duration invalid')
    row['duration_seconds'] = duration if math.isfinite(duration) and duration > 0 else None
    active = [s for s in row['streams'] if positive(s.get('nb_read_packets')) and
              s.get('codec_name') not in (None, '', 'unknown')]
    pictures = [s for s in active if s.get('codec_type') == 'video' and
                not s.get('disposition', {}).get('attached_pic') and
                positive(s.get('width')) and positive(s.get('height'))]
    row['picture_pixels'] = max((s['width'] * s['height'] for s in pictures), default=0)
    if not pictures:
        row['issues'].append('no packet-backed video')
    if not any(s.get('codec_type') == 'audio' and positive(s.get('channels')) for s in active):
        row['issues'].append('no packet-backed audio')
    row['sidecars'] = {s.relative_to(root).as_posix(): sidecar(s, duration) for s in subs}
    row['subtitle_evidence'] = []
    if any(s.get('codec_type') == 'subtitle' for s in active):
        row['subtitle_evidence'].append('embedded_packets')
    if 'timed_text' in row['sidecars'].values():
        row['subtitle_evidence'].append('sidecar_cue')
    if required and not row['subtitle_evidence']:
        row['issues'].append('no subtitle evidence')
    return row


def scan_error(exc):
    raise exc


def season_report(root, season, expected, required):
    files, unmatched, orphans = [], [], []
    by_episode = defaultdict(list)
    for folder, dirs, names in os.walk(root, onerror=scan_error):
        folder = Path(folder)
        dirs[:] = sorted(d for d in dirs if not (folder / d).is_symlink())
        leaves = [folder / n for n in sorted(names) if not (folder / n).is_symlink() and (folder / n).is_file()]
        movies = [p for p in leaves if p.suffix.lower() in MOVIES]
        subs = defaultdict(list)
        for sub in (p for p in leaves if p.suffix.lower() in SUBS):
            # Prefer the longest exact stem; never lend one sidecar to two encodes.
            owners = [p for p in movies if sub.stem.startswith(p.stem) and
                      TAG.fullmatch(sub.stem[len(p.stem):])]
            longest = max((len(p.stem) for p in owners), default=0)
            owners = [p for p in owners if len(p.stem) == longest]
            if len(owners) == 1:
                subs[owners[0]].append(sub)
            else:
                orphans.append(sub.relative_to(root).as_posix())
        for movie in movies:
            ids = from_name(movie.stem, season)
            if not ids or re.search(r'(?<![a-z0-9])(?:samples?|trailers?|featurettes?|extras?)(?![a-z0-9])',
                                    movie.relative_to(root).as_posix(), re.I):
                unmatched.append(movie.relative_to(root).as_posix())
                continue
            row = inventory(movie, root, subs[movie], required)
            row['episodes'] = ids
            files.append(row)
            for n in ids:
                by_episode[n].append(row)
    verified, unverified, duplicates = [], [], {}
    for n in sorted(expected & by_episode.keys()):
        rows = by_episode[n]
        valid = [r for r in rows if not r['issues']]
        (verified if valid else unverified).append(n)
        if len(rows) > 1:
            best = max((r['picture_pixels'] for r in valid), default=0)
            winners = [r['path'] for r in valid if r['picture_pixels'] == best]
            # A short preview, alternate cut or multi-episode pack isn't comparable on pixels.
            comparable = (len({tuple(r['episodes']) for r in valid}) <= 1 and
                          (not valid or min(r['duration_seconds'] for r in valid) >=
                           0.95 * max(r['duration_seconds'] for r in valid)))
            if not comparable:
                winners = []
            duplicates[str(n)] = {'candidates': [r['path'] for r in rows],
                                  'preferred': winners[0] if len(winners) == 1 else None,
                                  'reason': ('largest verified picture' if len(winners) == 1 else
                                             'manual comparison' if valid else 'none verified')}
    return {'audit': 'local_season', 'season': season, 'require_subtitles': required,
            'expected': sorted(expected), 'verified': verified, 'unverified': unverified,
            'missing': sorted(expected - by_episode.keys()), 'unexpected': sorted(by_episode.keys() - expected),
            'files': files, 'duplicates': duplicates, 'unmatched_media': unmatched, 'orphan_sidecars': orphans}


def game_report(root, manifest):
    data = json.loads(manifest.read_text(encoding='utf8'))
    parts = data.get('parts') if isinstance(data, dict) else None
    if not isinstance(parts, list) or not parts:
        raise ValueError('manifest requires nonempty parts list')
    seen, numbers = set(), set()
    for row in parts:
        if not isinstance(row, dict):
            raise ValueError('invalid part')
        n, name, size, digest = (row.get(k) for k in ('part', 'name', 'bytes', 'sha256'))
        if (type(n) != int or n in numbers or type(size) != int or size <= 0 or
                not isinstance(name, str) or not name or name in {'.', '..'} or
                re.search(r'[/\\:\x00-\x1f]', name) or name.casefold() in seen or
                not isinstance(digest, str) or not re.fullmatch('[a-fA-F0-9]{64}', digest)):
            raise ValueError('invalid or duplicate manifest part')
        seen.add(name.casefold())
        numbers.add(n)
    if numbers != set(range(1, len(parts) + 1)):
        raise ValueError('manifest numbering must cover 1..N')
    report = {'audit': 'local_game_parts', 'expected': sorted(numbers), 'verified': [],
              'unverified': [], 'missing': [], 'files': []}
    for row in sorted(parts, key=lambda r: r['part']):
        path = root / row['name']
        result = dict(row, status='unverified')
        try:
            info = path.lstat()
            result['actual_bytes'] = info.st_size
            if not stat.S_ISREG(info.st_mode):
                result['issue'] = 'not a regular file'
            elif info.st_size != row['bytes']:
                result['issue'] = 'size mismatch'
            else:
                h = hashlib.sha256()
                with path.open('rb') as f:
                    for block in iter(lambda: f.read(1024 * 1024), b''):
                        h.update(block)
                result['actual_sha256'] = h.hexdigest()
                if h.hexdigest() == row['sha256'].lower():
                    result['status'] = 'verified'
                else:
                    result['issue'] = 'digest mismatch'
        except FileNotFoundError:
            result['status'] = 'missing'
        except OSError:
            result['issue'] = 'unreadable'
        report[result['status']].append(row['part'])
        report['files'].append(result)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    season = modes.add_parser('season', help='inspect one show under a local directory')
    season.add_argument('root', type=Path)
    season.add_argument('--season', type=int, required=True)
    season.add_argument('--episodes', required=True, help='expected numbers, e.g. 1-12 or 1,3-5')
    season.add_argument('--require-subtitles', action='store_true')
    game = modes.add_parser('game', help='verify all expected parts against a trusted local manifest')
    game.add_argument('root', type=Path)
    game.add_argument('--manifest', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if not args.root.is_dir() or args.root.is_symlink():
            raise ValueError('expected a real destination directory')
        if args.mode == 'game':
            report = game_report(args.root, args.manifest)
        else:
            if not 0 <= args.season <= 99:
                raise ValueError('season must be 0..99')
            report = season_report(args.root, args.season, episodes(args.episodes), args.require_subtitles)
        report['local_status'] = 'incomplete' if report['missing'] or report['unverified'] else 'verified'
        rc = int(report['local_status'] != 'verified')
    except (ValueError, OSError) as exc:
        report = {'local_status': 'error', 'error': 'local I/O error' if isinstance(exc, OSError) else str(exc)}
        rc = 2
    print(json.dumps(report, indent=2))
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
