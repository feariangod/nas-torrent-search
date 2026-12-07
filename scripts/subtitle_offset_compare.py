#!/usr/bin/env python3
"""Compare SRT/ASS cue start times; a statistical aid, not proof of dialogue sync."""

import argparse
import re
import statistics
import sys

SRT_TIME = re.compile(r"(\d\d):(\d\d):(\d\d)[,.](\d{1,3})")


def _hms(h, m, s, frac="0"):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac.ljust(3, "0")) / 1000


def load(path):
    with open(path, "rb") as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("subtitle exceeds 16 MiB")
    for enc in (("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "gb18030", "big5")):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit(f"cannot decode {path}")

    cues = []
    if path.lower().endswith(".ass") or path.lower().endswith(".ssa"):
        for line in text.splitlines():
            if not line.startswith("Dialogue:"):
                continue
            parts = line.split(",", 9)
            if len(parts) < 10:
                continue
            def ass_time(v):
                h, m, s = v.strip().split(":")
                return int(h) * 3600 + int(m) * 60 + float(s)
            try:
                cues.append((ass_time(parts[1]), ass_time(parts[2])))
            except ValueError:
                continue
    else:
        for block in re.split(r"\n\s*\n", text.replace("\r", "")):
            m = re.search(r"(\d\d:\d\d:\d\d[,.].{0,3})\s*-->\s*(\d\d:\d\d:\d\d[,.].{0,3})", block)
            if not m:
                continue
            def tc(v):
                g = SRT_TIME.match(v)
                return _hms(*g.groups()) if g else None
            a, b = tc(m.group(1)), tc(m.group(2))
            if a is not None and b is not None:
                cues.append((a, b))
    if not cues:
        raise SystemExit(f"no cues parsed from {path}")
    return sorted(cues)


def deltas(ref, cand, lo=None, hi=None):
    from bisect import bisect_left
    starts = sorted(c[0] for c in cand)
    out = []
    for a, _ in ref:
        if lo is not None and a < lo:
            continue
        if hi is not None and a > hi:
            continue
        i = bisect_left(starts, a)
        candidates = starts[max(0, i-1):i+1]
        out.append(min(candidates, key=lambda c: abs(c-a)) - a)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("reference")
    ap.add_argument("candidate")
    ap.add_argument("--from", dest="lo", type=float, default=None, help="only compare cues at/after this many seconds")
    ap.add_argument("--to", dest="hi", type=float, default=None, help="only compare cues at/before this many seconds")
    args = ap.parse_args()

    ref = load(args.reference)
    cand = load(args.candidate)
    d = deltas(ref, cand, args.lo, args.hi)
    if not d:
        raise SystemExit("no overlapping cues in the selected window")

    med = statistics.median(d)
    n = len(d)
    thirds = [d[: n // 3] or d, d[n // 3: 2 * n // 3] or d, d[2 * n // 3:] or d]
    per_third = [round(statistics.median(t), 3) for t in thirds]

    print(f"reference : {args.reference}  cues={len(ref)}  last={ref[-1][0]:.1f}s")
    print(f"candidate : {args.candidate}  cues={len(cand)}  last={cand[-1][0]:.1f}s")
    print(f"compared  : {n} cues" + (f"  window={args.lo}..{args.hi}" if args.lo or args.hi else ""))
    print(f"median    : {med:+.3f}s")
    print(f"per-third : {per_third}   (flat ⇒ constant offset, slope ⇒ drift)")
    print(f"within0.2 : {sum(1 for x in d if abs(x) <= 0.2) / n:.0%}")
    print(f"within0.5 : {sum(1 for x in d if abs(x) <= 0.5) / n:.0%}")

    verdict = "same timeline" if abs(med) <= 0.2 else "offset — retime by " + f"{-med:+.3f}s"
    spread = max(per_third) - min(per_third)
    if spread > 0.5:
        verdict += " | WARNING: per-third spread > 0.5s ⇒ probable drift / different cut, do not blind-retime"
    print("verdict   : " + verdict)
    return 0


if __name__ == "__main__":
    sys.exit(main())
