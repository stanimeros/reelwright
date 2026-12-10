#!/usr/bin/env python3
"""
add_music.py — bake a music bed into a finished export (any mp4), under the
voice: the "with music" variant of a render, no Remotion re-render needed.

  tools/video/add_music.py <video.mp4> --track <file> [--under 18] [--start 0|drop]
      [--duck 6] [--fade-in 0.5] [--fade-out 1.0] [--out <path>] [--no-loudnorm]

  --track     a file in public/library/music/ (name as in index.md) or any path.
              Only CC0 / public-domain tracks from the library are safe to
              publish (cc0_music.py); the license is printed from index.json.
  --under     music loudness this many LU under the video's own (voice)
              loudness (default 18 ≈ the repo's ad-bed level: clearly there,
              never fighting the words)
  --start     seconds into the track, or "drop" = music_beats.py's first drop
              (where the beat kicks in; else its loudest section)
  --duck      extra dB the music dips while the voice is speaking (sidechain
              on the video's audio; 0 = off)
  --out       default: <video stem>_music.mp4 (render.py --both passes <name>_tiktok.mp4)

How: measures integrated loudness of the video and of the used track segment
(ffmpeg loudnorm), gains the track to (video − under), fades it in/out, ducks
it under the voice, mixes (video stream copied, not re-encoded) and
normalizes the result to −14 LUFS / −1.5 dBTP like render.py.
Prints "✓ <out>  <track> (<license>, <source>)".
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402
from normalize_audio import measure, normalize  # noqa: E402

LIB = ROOT / "public" / "library" / "music"


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def loudness(path, start=0.0, dur=None):
    """Integrated loudness (LUFS) of a file or of [start, start+dur]."""
    src = path
    if start or dur:
        tmp = Path("/tmp") if not ROOT.joinpath("out").exists() else ROOT / "out"
        src = tmp / f".add_music_seg_{Path(path).stem}.wav"
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start), "-i", str(path)]
        if dur:
            cmd += ["-t", str(dur)]
        subprocess.run(cmd + ["-vn", "-ac", "2", str(src)], check=True)
    try:
        return float(measure(src, -14, -1.5, 11)["input_i"])
    finally:
        if src != path:
            Path(src).unlink(missing_ok=True)


def resolve_track(t):
    p = Path(t)
    if p.exists():
        return p.resolve()
    if (LIB / t).exists():
        return LIB / t
    sys.exit(f"Error: track not found: {t} (looked in {LIB}; fetch the library with cc0_music.py library)")


def license_of(track):
    idx = LIB / "index.json"
    if idx.exists() and track.parent == LIB:
        e = json.loads(idx.read_text(encoding="utf-8")).get(track.name)
        if e:
            return f"{e['license']}, {e['source']}"
    return "license unknown — not from the CC0 library, check before publishing"


def drop_start(track):
    r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "music_beats.py"), str(track)],
                       capture_output=True, text=True)
    try:
        d = json.loads(r.stdout[r.stdout.index("{"):])  # after its "✓ …" summary line
        return float((d.get("drops") or [None])[0] or d.get("loudest", {}).get("start") or 0)
    except (ValueError, TypeError, AttributeError):
        return 0.0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", type=Path)
    p.add_argument("--track", required=True)
    p.add_argument("--under", type=float, default=18.0)
    p.add_argument("--start", default="0")
    p.add_argument("--duck", type=float, default=6.0)
    p.add_argument("--fade-in", type=float, default=0.5)
    p.add_argument("--fade-out", type=float, default=1.0)
    p.add_argument("--out", type=Path)
    p.add_argument("--no-loudnorm", action="store_true")
    a = p.parse_args()

    video = a.video.resolve()
    if not video.exists():
        sys.exit(f"Error: {video} not found")
    track = resolve_track(a.track)
    out = a.out or video.with_name(f"{video.stem}_music.mp4")
    start = drop_start(track) if a.start == "drop" else float(a.start)
    vdur = duration(video)
    if duration(track) - start < vdur:
        print(f"  note: track is shorter than the video from {start:.1f}s — it will loop", file=sys.stderr)

    v_lufs = loudness(video)
    m_lufs = loudness(track, start, min(vdur, max(1.0, duration(track) - start)))
    gain = (v_lufs - a.under) - m_lufs
    fo_start = max(0.0, vdur - a.fade_out)
    music = (f"[1:a]atrim=start={start},asetpts=PTS-STARTPTS,aloop=loop=-1:size=2e9,atrim=duration={vdur},"
             f"volume={gain:.2f}dB,afade=t=in:d={a.fade_in},afade=t=out:st={fo_start:.3f}:d={a.fade_out}[m]")
    if a.duck > 0:
        # ratio sized so a loud voice pulls the bed down ≈ --duck dB
        ratio = max(1.5, 1 + a.duck / 3)
        graph = (f"{music};[0:a]asplit=2[v][sc];"
                 f"[m][sc]sidechaincompress=threshold=0.03:ratio={ratio:.1f}:attack=30:release=400:makeup=1[md];"
                 f"[v][md]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        graph = f"{music};[0:a][m]amix=inputs=2:duration=first:normalize=0[a]"
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video), "-i", str(track),
           "-filter_complex", graph, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", str(out)]
    if subprocess.run(cmd).returncode != 0:
        sys.exit("Error: ffmpeg mix failed")
    if not a.no_loudnorm:
        normalize(str(out), lufs=-14, tp=-1.5, backup=False)
    rel = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    print(f"✓ {rel}  {track.name} from {start:.1f}s, {a.under:g} LU under the voice "
          f"(gain {gain:+.1f} dB, duck {a.duck:g} dB) — {license_of(track)}")


if __name__ == "__main__":
    main()
