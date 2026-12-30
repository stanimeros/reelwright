"""Shared audio helpers for the video tools: decode, loudness envelope, and the
speech-boundary detectors every cut decision uses.

All boundaries come from one 10 ms RMS envelope (dBFS). Two thresholds per
clip, both relative to the clip's own noise floor / speech level so they work
for quiet and loud recordings alike:

  * voice  — "clearly speaking": max(floor + 12 dB, peak - 30 dB)
  * soft   — "still audible": floor + 10/12 dB. Used to extend a boundary
             through soft onsets (σ/φ/θ fricatives before the vowel) and
             through the decay of the last syllable (vowel ring-out, final ς).

Why two: the old check (threshold = last-word level - 10 dB) declared speech
over while the final vowel was still ~30 dB above the noise floor, so cuts
landed 40-160 ms before the voice actually stopped (see check_cuts.py).
"""
import math
import subprocess

import numpy as np

SR = 16000
HOP = 0.01  # envelope resolution (s)


def speech_spans(audio, min_silence=1.0, pad=0.4):
    """[(start, end)] s of speech in a 16 kHz array (Silero VAD, the copy that ships with faster-whisper)."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    o = VadOptions(min_silence_duration_ms=int(min_silence * 1000), speech_pad_ms=int(pad * 1000))
    return [(s["start"] / SR, s["end"] / SR) for s in get_speech_timestamps(audio, o)]


def load_audio(path, sr=SR):
    """Decode any media file to mono float32 at `sr` via ffmpeg (no PyAV)."""
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
         "-ar", str(sr), "-f", "f32le", "-"],
        capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg could not decode {path}: {r.stderr.decode(errors='replace').strip()}")
    return np.frombuffer(r.stdout, np.float32).copy()


def envelope_db(audio, sr=SR, hop=HOP):
    """RMS envelope in dBFS, one value per `hop` seconds."""
    h = int(sr * hop)
    n = len(audio) // h
    if n == 0:
        return np.full(1, -120.0)
    rms = np.sqrt((audio[: n * h].reshape(n, h).astype(np.float64) ** 2).mean(1))
    return 20 * np.log10(rms + 1e-9)


def file_envelope(path):
    return envelope_db(load_audio(path))


class Levels:
    """Per-clip reference levels."""

    def __init__(self, db):
        self.db = db
        self.floor = float(np.percentile(db, 10))
        self.peak = float(np.percentile(db, 99.5))
        self.voice = max(self.floor + 12, self.peak - 30)
        self.soft_start = self.floor + 10  # breaths sit ~floor+6, fricatives higher
        self.soft_end = self.floor + 12


def _quiet_run(db, i, thr, n):
    return i + n <= len(db) and (db[i: i + n] < thr).all()


def voice_regions(db, lv=None, min_voice=0.05, min_gap=0.08):
    """[(start_s, end_s)] of sustained voice (>= lv.voice), soft edges included."""
    lv = lv or Levels(db)
    on = db >= lv.voice
    regions, i, n = [], 0, len(db)
    mv, mg = int(min_voice / HOP), int(min_gap / HOP)
    while i < n:
        if on[i]:
            j = i
            while j < n and on[j]:
                j += 1
            if j - i >= mv:
                if regions and i - regions[-1][1] < mg:
                    regions[-1][1] = j
                else:
                    regions.append([i, j])
            i = j
        else:
            i += 1
    out = []
    for a, b in regions:
        out.append((soft_onset(db, a, lv) * HOP, tail_end(db, b, lv) * HOP))
    return out


def soft_onset(db, i, lv, max_back=0.35, max_hole=0.06):
    """Walk back from voice index `i` through the soft onset (fricative, stop
    burst) while the level stays >= soft_start, allowing short holes (stop
    closures). Returns an index."""
    lo = lv.soft_start
    limit = max(0, i - int(max_back / HOP))
    hole = int(max_hole / HOP)
    k = i
    j = i - 1
    while j >= limit:
        if db[j] >= lo:
            k = j
            j -= 1
            continue
        # a short dip followed (further back) by more soft sound = same onset
        back = db[max(limit, j - hole): j]
        if len(back) and (back >= lo).any():
            j -= 1
            continue
        break
    return k


TAIL_BURST = 0.25    # a burst this short after a closure ...
TAIL_SILENCE = 0.20  # ... followed by this much quiet = rest of the same word


def tail_end(db, i, lv, max_fwd=0.5, _depth=0):
    """Walk forward from index `i` (where the voiced part drops) through the
    decay of the last syllable until the level stays below soft_end for 40 ms,
    or a new word clearly starts (rise of >= 10 dB back above voice level,
    then the cut belongs at the dip). Returns an index.

    A stop consonant inside the last word ("Κούτ|α") looks like a dip + new
    word; it is told apart by what follows: a short burst (<= TAIL_BURST) and
    then real silence (>= TAIL_SILENCE) is the rest of the same word."""
    lo = lv.soft_end
    limit = min(len(db), i + int(max_fwd / HOP))
    run = 4
    end = None
    j, mn, mn_i = i, np.inf, i
    while j < limit:
        if _quiet_run(db, j, lo, run):
            end = j
            break
        if db[j] < mn:
            mn, mn_i = db[j], j
        if db[j] >= lv.voice and db[j] > mn + 10 and j - mn_i >= 1:
            end = mn_i  # next word: stop at the dip between them
            break
        j += 1
    if end is None:
        # never under the clip's soft_end: a pause whose room/motor noise sits above the
        # clip-wide floor (fan, drone props, street). Settle on the LOCAL floor instead — the
        # quietest 10% of the next 1 s + 6 dB — else every --fix pass pushed the cut 0.5 s
        # further into the noise without ever converging (20261215: 3 passes, cut gone).
        local = db[i: min(len(db), i + int(1.0 / HOP))]
        if len(local) > run:
            lo2 = float(np.percentile(local, 10)) + 6
            if lo2 > lo:
                for k in range(i, limit):
                    if _quiet_run(db, k, lo2, run):
                        return k
        return limit
    if _depth < 3:
        # sound coming back shortly after `end`: same word (burst) or next word?
        rise = next((k for k in range(end, min(len(db), end + int(0.15 / HOP))) if db[k] >= lv.voice), None)
        if rise is not None:
            b_end = tail_end(db, rise, lv, max_fwd=TAIL_BURST + 0.1, _depth=_depth + 1)
            sil = int(TAIL_SILENCE / HOP)
            if b_end - rise <= int(TAIL_BURST / HOP) and _quiet_run(db, b_end, lo, sil):
                return b_end
    return end


def speech_onset(db, lv=None, t_from=0.0, t_to=None):
    """Seconds where speech starts (soft onset included) in [t_from, t_to]."""
    lv = lv or Levels(db)
    a = int(t_from / HOP)
    b = len(db) if t_to is None else min(len(db), int(t_to / HOP))
    run = 5
    for i in range(a, max(a, b - run)):
        if (db[i: i + run] >= lv.voice).all():
            return soft_onset(db, i, lv) * HOP
    return None


def clipped_start(db, lv=None):
    """How a take's recording begins — for "tap record and talk" takes whose
    capture can start after the voice:
      None       quiet first 10 ms: the first sound was recorded (even if the
                 voice rises 20-40 ms later — a tight but complete start)
      "rising"   sound in the first 10 ms but well below speaking level and
                 climbing: the attack may be caught, or the word's beginning
                 lost — can't tell from audio (BH1 «Ακριβώς» intact vs BA2
                 «Κρατήσεις» heard as «Επιτήσεις», both ~12 dB): check the
                 transcript's first word / listen
      "clipped"  first 10 ms already at speaking level (>= the median voice
                 level - 12 dB): the recording began mid-sound, the first
                 sound — often the whole first word — is gone
    Measured on 55 takes (2026-10-20): clean starts sit at floor-10..+6 dB,
    clipped ones at speech level (floor+23..42 dB)."""
    lv = lv or Levels(db)
    first = float(db[0])
    if first < max(lv.soft_start, lv.floor + 8):
        return None
    voiced = db[db >= lv.voice]
    speech = float(np.median(voiced)) if len(voiced) else lv.peak
    return "clipped" if first >= max(lv.voice, speech - 12) else "rising"


def speech_end_after(db, t, lv=None, lookback=0.3):
    """End of the speech that is going on around time `t` (the last syllable's
    decay included). If the voice already stopped before `t`, returns where it
    stopped (<= t). Seconds."""
    lv = lv or Levels(db)
    i = min(len(db) - 1, int(round(t / HOP)))
    # last voiced index at or before t (within lookback), else nothing to protect
    lb = max(0, i - int(lookback / HOP))
    voiced = np.nonzero(db[lb: i + 1] >= lv.voice)[0]
    if len(voiced) == 0:
        # maybe t is inside a soft decay that started before the lookback
        if db[i] >= lv.soft_end:
            return tail_end(db, lb, lv) * HOP
        # already quiet at t: where the sound stopped (was `t` itself → a 0 ms margin, so a
        # cut placed in silence after a long decay could never pass check_cuts)
        loud = np.nonzero(db[lb: i + 1] >= lv.soft_end)[0]
        return (lb + loud[-1] + 1) * HOP if len(loud) else lb * HOP
    j = lb + voiced[-1]
    # keep riding while voiced continues past t
    while j + 1 < len(db) and db[j + 1] >= lv.voice:
        j += 1
    return tail_end(db, j + 1, lv) * HOP


def next_sound_after(db, t, lv, window=0.25):
    """First time after `t` (within window) the level rises to voice again."""
    i = int(round(t / HOP))
    for j in range(i, min(len(db), i + int(window / HOP))):
        if db[j] >= lv.voice:
            return j * HOP
    return None


def prev_sound_before(db, t, lv, window=0.25):
    """Last time before `t` (within window) the level was at voice."""
    i = int(round(t / HOP))
    for j in range(i - 1, max(-1, i - int(window / HOP)), -1):
        if db[j] >= lv.voice:
            return (j + 1) * HOP
    return None


def _ceil2(x):
    return math.ceil(x * 100 - 1e-6) / 100


def _floor2(x):
    return math.floor(x * 100 + 1e-6) / 100


def cut_after(db, lv, tail, pad=0.08):
    """Cut point (s, 2 decimals, rounded up) `pad` after speech that decays at
    `tail`, but never into a following sound: then halfway into the gap."""
    nxt = next_sound_after(db, tail, lv, window=2 * pad + 0.05)
    t = tail + pad
    if nxt is not None:
        # the next word's soft onset (σ/φ/θ) starts before its voiced part
        nxt = max(tail, soft_onset(db, int(round(nxt / HOP)), lv) * HOP)
        if nxt < t + 0.02:
            t = (tail + nxt) / 2
    return _ceil2(t)


def cut_before(db, lv, onset, pad=0.08):
    """Cut point (s, 2 decimals, rounded down) `pad` before a voice `onset`,
    but never into a preceding sound: then halfway into the gap."""
    prev = prev_sound_before(db, onset, lv, window=2 * pad + 0.05)
    t = onset - pad
    if prev is not None:
        # the previous word keeps decaying after its last voiced frame
        prev = min(onset, tail_end(db, int(round(prev / HOP)), lv) * HOP)
        if prev > t - 0.02:
            t = (prev + onset) / 2
    return max(0.0, _floor2(t))


def utterance_end(db, t_hint, lv=None, bridge=0.3, max_ext=1.0):
    """End of a whole utterance whose last word whisper places at `t_hint`
    (whisper word ends can be 0.1-0.5 s early, e.g. "Excel" ending 0.5 s
    before the voice does). Follows the speech forward, bridging pauses up to
    `bridge` s, until real silence; never more than `max_ext` past t_hint.
    Use for the END OF A TAKE, where nothing after the line is wanted."""
    lv = lv or Levels(db)
    end = speech_end_after(db, t_hint, lv)
    limit = t_hint + max_ext
    while True:
        nxt = next_sound_after(db, end, lv, window=bridge)
        if nxt is None or nxt > limit:
            return end
        i = int(round(nxt / HOP))
        while i + 1 < len(db) and db[i + 1] >= lv.voice:
            i += 1
        new = tail_end(db, i + 1, lv) * HOP
        if new <= end:
            return end
        end = new


def speech_start_at(db, t, lv=None, window=1.0, onset_zone=0.15):
    """Where the speech that a cut at `t` lets in starts.

    Returns (onset_s, mid_speech). If `t` is in a pause: the next onset at/after
    t (soft onset may lie before t = the cut clips it). If `t` lands inside a
    voiced run: its soft onset when that is within `onset_zone` before t (the
    cut clips the start of the word), else mid_speech=True — a deliberate
    mid-sentence cut that has no onset to protect."""
    lv = lv or Levels(db)
    i = min(len(db) - 1, max(0, int(round(t / HOP))))
    if db[i] >= lv.voice:
        k = i
        while k > 0 and db[k - 1] >= lv.voice:
            k -= 1
        s = soft_onset(db, k, lv) * HOP
        return (s, False) if t - s <= onset_zone else (s, True)
    return speech_onset(db, lv, t, t + window), False


def pause_cuts(db, lv, min_pause=0.6, pad=0.08, min_cut=0.2, t_from=0.0, t_to=None):
    """Jump-cut ranges over the pauses between speech: a pause runs from where
    the previous word has decayed to the next word's (soft) onset, it must be
    >= min_pause, and the cut keeps `pad` of it on both sides (so a breath of
    2*pad remains). Only pauses fully inside [t_from, t_to] (s) count.
    → [{start, end, dur, pause_start, pause_end}] (seconds)."""
    regions = voice_regions(db, lv)
    out = []
    for (_, a_end), (b_start, _) in zip(regions, regions[1:]):
        if b_start - a_end < min_pause or a_end < t_from or (t_to is not None and b_start > t_to):
            continue
        s, e = _ceil2(a_end + pad), _floor2(b_start - pad)
        if e - s >= min_cut:
            out.append({"start": s, "end": e, "dur": round(e - s, 2),
                        "pause_start": round(a_end, 2), "pause_end": round(b_start, 2)})
    return out


def flatness(audio, sr=SR, hop=0.05):
    """Spectral flatness per `hop` window (0..1): ~0.1–0.25 for voiced speech (vowels have harmonics),
    ≥0.33 for noise — a throat-clear, cough, breath into the mic, a bump. Index i covers [i*hop, (i+1)*hop).
    Measured 20261215 IMG_1496 74.4–74.95 s (throat-clear whisper called «Εμ»): 0.34–0.45 at speech level."""
    n = int(sr * hop)
    k = len(audio) // n
    if k == 0:
        return np.zeros(0)
    x = audio[: k * n].reshape(k, n) * np.hanning(n)
    sp = np.abs(np.fft.rfft(x, axis=1)) + 1e-9
    return np.exp(np.log(sp).mean(axis=1)) / sp.mean(axis=1)


def word_dip(db, t, window=0.15, min_drop=10.0):
    """Best cut point between two words that TOUCH (no silence between them): of the local minima of the
    envelope within ±window of t (whisper's boundary between the words) that lie ≥ min_drop dB under the
    louder side within 0.25 s, the one NEAREST to t — not the deepest: the deepest is often the next word
    boundary (20261215 «έπιπλο|Και|αυτό»: dips at 28.70 and 28.94; the deeper one would keep «Και»).
    None if there is none. «…ύψος. Δηλαδή»: no sample under the voice level, but a 20 dB dip at 23.9."""
    i0, i1 = max(1, int((t - window) / HOP)), min(len(db) - 1, int((t + window) / HOP) + 1)
    w = int(0.25 / HOP)
    best = None
    for k in range(i0, i1):
        if not (db[k] <= db[k - 1] and db[k] <= db[k + 1]):
            continue
        left, right = db[max(0, k - w): k], db[k + 1: k + 1 + w]
        if not len(left) or not len(right) or min(left.max(), right.max()) - db[k] < min_drop:
            continue
        if best is None or abs(k * HOP - t) < abs(best * HOP - t) - 1e-9 or (
                abs(abs(k * HOP - t) - abs(best * HOP - t)) < 0.02 and db[k] < db[best]):
            best = k
    return None if best is None else round(best * HOP, 2)


HELD_CHANGE = 1.12  # spectral change over 100 ms below this = one sound held steady (see held_runs)


def held_runs(audio, db, lv, t_from=0.0, t_to=None, min_len=0.3, sr=SR):
    """[(start, end)] s of HELD voiced sound — one vowel/hum kept steady ≥ min_len: «εεε», «ααα», «εμμ», a
    drawn-out word end («καιιι»). Speech changes its spectrum every ~0.1 s; a hesitation doesn't. Measure:
    RMS change of the log spectrum (100 Hz–4 kHz, 25 ms frames) over 100 ms, voiced frames only.
    20261215 IMG_1496: «εεε» median 0.97, «καιιι» 1.01, speech 1.39–1.54 (its lowest quarter ≥ 1.17)."""
    a = max(0, int(t_from * sr) - int(0.12 * sr))
    b = len(audio) if t_to is None else min(len(audio), int(t_to * sr) + int(0.03 * sr))
    n, hop = int(0.025 * sr), int(HOP * sr)
    x = audio[a:b]
    k = (len(x) - n) // hop
    if k < 15:
        return []
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::hop][:k] * np.hanning(n)
    sp = np.log(np.abs(np.fft.rfft(fr, axis=1))[:, 4:160] + 1e-6)
    sp -= sp.mean(axis=1, keepdims=True)
    ch = np.full(k, 9.0)
    ch[10:] = np.sqrt(((sp[10:] - sp[:-10]) ** 2).mean(axis=1))
    i0 = a // hop
    held = np.array([ch[i] < HELD_CHANGE and 0 <= i0 + i < len(db) and db[i0 + i] >= lv.voice for i in range(k)])
    # bridge 30 ms flickers
    out, i = [], 0
    while i < k:
        if held[i]:
            j = i
            while j < k and (held[j] or (j + 3 < k and held[j + 1: j + 4].any())):
                j += 1
            s_, e_ = (i0 + i - 10) * HOP, (i0 + j) * HOP  # the 100 ms window looks back: run starts 10 frames earlier
            if e_ - s_ >= min_len and e_ > t_from and (t_to is None or s_ < t_to):
                out.append((round(max(s_, t_from), 2), round(e_ if t_to is None else min(e_, t_to), 2)))
            i = j
        else:
            i += 1
    return out

