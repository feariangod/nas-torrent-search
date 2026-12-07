#!/usr/bin/env python3
"""Usage: python3 scripts/score_subtitle_candidates.py VIDEO SUBTITLE_OR_DIR [MORE ...]. Compare the last dialogue cue with the locally probed duration."""

from __future__ import annotations

import os
import re
import subprocess
import sys

VIDEO_EXTS = (".mkv", ".mp4", ".ts", ".m2ts", ".avi")
SUB_EXTS = (".srt", ".ass", ".ssa")

# Rows that legitimately sit at/past the tail but are not dialogue.
SIGNATURE_MARKERS = (
    "the sub-man",
    "@fix",
    "zimuxia",
    "关注新浪",
    "字幕侠",
    "字幕组",
    "www.",
    ".com",
    ".cn",
    ".tv",
)

TIME_RE = re.compile(r"\s*(\d+):(\d+):(\d+)[.,:](\d+)")
SRT_CUE_RE = re.compile(
    r"(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*\n"
    r"(.*?)(?=\n\s*\n|\Z)",
    re.S,
)
ASS_STRIP_RE = re.compile(r"\{[^}]*\}")
DRAWING_RE = re.compile(r"^\s*m\s+-?\d", re.I)
HAN_RE = re.compile(r"[\u4e00-\u9fff]")


def parse_time(text: str) -> float | None:
    m = TIME_RE.match(text)
    if not m:
        return None
    h, mi, se, frac = m.groups()
    frac_val = int(frac) / (1000.0 if len(frac) == 3 else 100.0)
    return int(h) * 3600 + int(mi) * 60 + int(se) + frac_val


def read_text(path: str) -> tuple[str, str]:
    """Decode a subtitle file, sniffing encoding. Returns (text, encoding_name)."""
    with open(path, "rb") as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("subtitle exceeds 16 MiB")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    for enc in ("utf-8", "gb18030", "big5", "latin-1"):
        try:
            text = raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
        if "\x00" not in text[:400]:
            return text, enc
    return raw.decode("utf-8", errors="replace"), "replace"


def is_noise(text: str) -> bool:
    """True for rows that are not dialogue (signature cards, vector drawings)."""
    body = ASS_STRIP_RE.sub("", text).replace("\\N", " ").strip()
    if not body:
        return True
    if DRAWING_RE.match(body):
        return True
    low = body.lower()
    return any(mark in low for mark in SIGNATURE_MARKERS)


def parse_subtitle(path: str) -> dict:
    text, enc = read_text(path)
    rows: list[tuple[float, float, str]] = []

    if path.lower().endswith((".ass", ".ssa")):
        for line in text.splitlines():
            if not line.startswith("Dialogue:"):
                continue
            parts = line.split(",", 9)
            if len(parts) < 3:
                continue
            start, end = parse_time(parts[1]), parse_time(parts[2])
            if start is None or end is None:
                continue
            rows.append((start, end, parts[-1]))
    else:
        for m in SRT_CUE_RE.finditer(text):
            start, end = parse_time(m.group(1)), parse_time(m.group(2))
            if start is None or end is None:
                continue
            rows.append((start, end, m.group(3)))

    rows.sort(key=lambda r: r[0])
    if not rows:
        raise ValueError("no parseable cues")
    dialogue = [r for r in rows if not is_noise(r[2])]
    han = sum(1 for r in rows if HAN_RE.search(ASS_STRIP_RE.sub("", r[2])))
    latin = sum(
        1
        for r in rows
        if re.search(r"[A-Za-z]", ASS_STRIP_RE.sub("", r[2])) and not HAN_RE.search(r[2])
    )

    return {
        "file": os.path.basename(path),
        "encoding": enc,
        "rows": len(rows),
        "dialogue_rows": len(dialogue),
        "first": rows[0][0] if rows else 0.0,
        "last_any": max((r[1] for r in rows), default=0.0),
        "last_dialogue": max((r[1] for r in dialogue), default=0.0),
        "han_rows": han,
        "latin_rows": latin,
        "bilingual_shape": han > 0 and latin > 0,
    }


def probe_duration(video: str) -> float | None:
    out = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-protocol_whitelist", "file", "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1", os.path.abspath(video),
        ],
        capture_output=True, text=True, timeout=120,
    ).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return None


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 1

    video = argv[1]
    duration = probe_duration(video) if os.path.exists(video) else None
    if duration is None:
        print(f"[warn] could not read duration from {video}; check ffprobe and file access")
        return 1

    print(f"video : {os.path.basename(video)}")
    print(f"length: {duration:.1f} s ({duration / 60:.2f} min)\n")

    candidates: list[dict] = []
    for root in argv[2:]:
        if os.path.isfile(root):
            paths = [root]
        else:
            paths = [
                os.path.join(root, n)
                for n in sorted(os.listdir(root))
                if n.lower().endswith(SUB_EXTS)
            ]
        for path in paths:
            try:
                info = parse_subtitle(path)
            except Exception as exc:  # noqa: BLE001 - reporting tool
                print(f"[skip] {os.path.basename(path)}: {exc}")
                continue
            info["overrun_dialogue"] = info["last_dialogue"] - duration
            info["overrun_any"] = info["last_any"] - duration
            candidates.append(info)

    if not candidates:
        print("no candidate subtitles found")
        return 2

    candidates.sort(key=lambda c: abs(c["overrun_dialogue"]))
    header = (
        f"{'file':<48}{'enc':<11}{'rows':>6}{'dlg':>6}"
        f"{'last_dlg':>10}{'overrun':>10}  verdict"
    )
    print(header)
    print("-" * len(header))
    for c in candidates:
        over = c["overrun_dialogue"]
        if over <= 0:
            verdict = "INSIDE  (ends before feature end)"
        elif over <= 35:
            verdict = "TAIL OVERRUN (likely version difference / preview)"
        else:
            verdict = "OVERRUN (preview or wrong cut)"
        print(
            f"{c['file'][:47]:<48}{c['encoding']:<11}{c['rows']:>6}{c['dialogue_rows']:>6}"
            f"{c['last_dialogue']:>10.1f}{over:>+10.1f}  {verdict}"
        )

    print(
        "\nNote: cue-count differences between bilingual ASS and single-language SRT are\n"
        "a FORMAT difference (each line stored twice + effect rows), not missing content.\n"
        "Confirm line-for-line by sampling the same dialogue segment in both.\n"
        "A candidate whose final dialogue row carries a 'to be continued' / 谢谢观赏 card\n"
        "at the true feature end is positive evidence — verify with a frame at that time."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
