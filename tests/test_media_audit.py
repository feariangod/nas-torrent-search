"""Offline checks. Only the integration test needs ffmpeg/ffprobe on PATH."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'media_audit.py'
sys.path.insert(0, str(SCRIPT.parents[1]))
from scripts import media_audit as audit


CUE = '1\n00:00:00,100 --> 00:00:00,800\nSynthetic caption.\n'


def streams(width=160, subtitle_packets=0):
    return {'streams': [
        {'codec_type': 'video', 'codec_name': 'ffv1', 'width': width, 'height': 90,
         'nb_read_packets': '4'},
        {'codec_type': 'audio', 'codec_name': 'pcm_s16le', 'channels': 1, 'nb_read_packets': '12'},
        {'codec_type': 'subtitle', 'codec_name': 'subrip', 'nb_read_packets': str(subtitle_packets)}],
        'format': {'duration': '1.0'}}


class LocalAudit(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = audit.main(list(map(str, args)))
        return rc, json.loads(out.getvalue())

    def season(self, *args):
        return self.cli('season', self.root, '--season', '1', '--episodes', '1-3', *args)

    def test_coverage_ranges_and_measured_preference(self):
        for name in ['Show.S01E01-E02.mkv', 'Show.S01E01-E02.4K.mkv', 'Show.S02E03.mkv']:
            (self.root / name).touch()
        with patch.object(audit, 'probe', side_effect=lambda path: streams(100 if '4K' in path.name else 320)):
            rc, report = self.season()
        self.assertEqual(rc, 1)
        self.assertEqual(report['verified'], [1, 2])
        self.assertEqual(report['missing'], [3])
        d = report['duplicates']['1']
        self.assertEqual(d['preferred'], 'Show.S01E01-E02.mkv')
        self.assertEqual(len(d['candidates']), 2)

    def test_no_faked_subtitles(self):
        for n in range(1, 4):
            (self.root / f'Show.S01E0{n}.mkv').touch()
        (self.root / 'Show.S01E01.eng.srt').write_text(CUE, encoding='utf8')
        (self.root / 'Show.S01E02.srt').write_text('00:00:05,000 --> 00:00:01,000\nhi')
        (self.root / 'Show.S01E03.srt').write_text('1\n00:00:00,100 --> 00:00:00,800\n')
        (self.root / 'Other.S01E03.srt').write_text(CUE, encoding='utf8')
        with patch.object(audit, 'probe', return_value=streams()):
            rc, report = self.season('--require-subtitles')
        self.assertEqual(rc, 1)
        self.assertEqual(report['unverified'], [2, 3])
        self.assertEqual(report['verified'], [1])
        self.assertEqual(report['orphan_sidecars'], ['Other.S01E03.srt'])

    def test_cover_art_or_no_audio_not_verified(self):
        (self.root / 'S01E01.mkv').touch()
        for i in (0, 1):
            data = streams(subtitle_packets=1)
            if i == 0:
                data['streams'][0]['disposition'] = {'attached_pic': 1}
            else:
                data['streams'][1]['nb_read_packets'] = 'N/A'
            with patch.object(audit, 'probe', return_value=data):
                rc, report = self.season()
                self.assertEqual((rc, report['unverified']), (1, [1]))

    def test_extras_and_distinct_cuts(self):
        for name in ['Show.S01E01.a.mkv', 'Show.S01E01.b.mkv', 'Show.S01E03.Sample.mkv']:
            (self.root / name).touch()
        def cut(path):
            data = streams(320 if '.a.' in path.name else 160)
            data['format']['duration'] = '2' if '.a.' in path.name else '4'
            return data
        with patch.object(audit, 'probe', side_effect=cut):
            _, report = self.season()
        self.assertEqual(report['missing'], [2, 3])
        self.assertIsNone(report['duplicates']['1']['preferred'])
        self.assertIn('Show.S01E03.Sample.mkv', report['unmatched_media'])

    def test_ambiguous_sidecar_and_out_of_window_vtt(self):
        for name in ['S01E01.mkv', 'S01E01.mp4', 'S01E02.mkv', 'S01E03.mkv']:
            (self.root / name).touch()
        (self.root / 'S01E01.eng.srt').write_text(CUE)
        (self.root / 'S01E02.vtt').write_text('WEBVTT\n\n01:00.000 --> 01:00.200\nhi')
        (self.root / 'S01E03.en.vtt').write_text('WEBVTT\n\n00:00.000 --> 00:00.200\nhi')
        with patch.object(audit, 'probe', return_value=streams()):
            _, report = self.season('--require-subtitles')
        self.assertEqual(report['verified'], [3])
        self.assertEqual(report['orphan_sidecars'], ['S01E01.eng.srt'])

    def test_corrupt_local_media(self):
        (self.root / 'S01E01.mkv').write_bytes(b'not a container')
        rc, report = self.season()
        self.assertEqual((rc, report['verified'], report['unverified']), (1, [], [1]))

    def test_missing_probe(self):
        (self.root / 'S01E01.mp4').touch()
        with patch.object(subprocess, 'run', side_effect=FileNotFoundError()):
            rc, report = self.season()
        self.assertEqual(rc, 1)
        self.assertEqual(report['unverified'], [1])
        self.assertIn('ffprobe unavailable', report['files'][0]['issues'])

    def test_game_parts(self):
        parts = [{'part': n, 'name': f'Demo.part{n}.bin', 'bytes': 3,
                  'sha256': hashlib.sha256(b'abc').hexdigest()} for n in range(1, 4)]
        manifest = self.root / 'parts.json'
        manifest.write_text(json.dumps({'parts': parts}))
        (self.root / parts[0]['name']).write_bytes(b'abc')
        (self.root / parts[2]['name']).write_bytes(b'bad')
        rc, report = self.cli('game', self.root, '--manifest', manifest)
        self.assertEqual((rc, report['verified'], report['missing'], report['unverified']), (1, [1], [2], [3]))
        for row in parts[1:]:
            (self.root / row['name']).write_bytes(b'abc')
        self.assertEqual(self.cli('game', self.root, '--manifest', manifest)[0], 0)
        parts[0]['name'] = '../escape'
        manifest.write_text(json.dumps({'parts': parts}))
        self.assertEqual(self.cli('game', self.root, '--manifest', manifest)[0], 2)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'requires ffmpeg and ffprobe')
    def test_generated_delivery(self):
        # One locally generated picture/tone with one embedded cue. No external media.
        cue = self.root / 'source.srt'
        cue.write_text(CUE, encoding='utf8')
        movie = self.root / 'Demo.S01E01.mkv'
        subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
                        'color=c=blue:s=160x90:r=4', '-f', 'lavfi', '-i', 'sine=frequency=440',
                        '-i', str(cue), '-t', '1', '-map', '0:v', '-map', '1:a', '-map', '2:s',
                        '-c:v', 'ffv1', '-c:a', 'pcm_s16le', '-c:s', 'srt',
                        '-metadata:s:s:0', 'language=eng', str(movie)], check=True, timeout=30)
        cue.unlink()
        cmd = [sys.executable, str(SCRIPT), 'season', str(self.root), '--season', '1',
               '--require-subtitles', '--episodes']
        result = subprocess.run(cmd + ['1'], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['verified'], [1])
        inv = report['files'][0]['streams']
        self.assertEqual([s['codec_name'] for s in inv], ['ffv1', 'pcm_s16le', 'subrip'])
        self.assertEqual(inv[2]['tags']['language'], 'eng')
        self.assertGreater(int(inv[2]['nb_read_packets']), 0)
        result = subprocess.run(cmd + ['1-2'], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['missing'], [2])


if __name__ == '__main__':
    unittest.main()
