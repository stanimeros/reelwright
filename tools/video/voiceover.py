#!/usr/bin/env python3
"""
voiceover.py — AI voice-over with ElevenLabs Eleven v4: find a voice for a language,
then speak a script line by line into audio clips + word-timed subtitles that drop
straight into a composition (kit VoiceTrack + subtitles).

  tools/video/voiceover.py quota
  tools/video/voiceover.py voices --lang el|en [--gender female|male] [--library] [--previews <dir>] [--limit 12]
  tools/video/voiceover.py pick   --client <c> --lang el|en <voice_id> [--add <public_owner_id>]
  tools/video/voiceover.py tts    --client <c> --lang el|en --script <lines.txt> --out <public/<c>/clips/<CLIP>/vo>
                                  [--subs <src/.../reel/<CLIP>/subs>] [--js <src/.../reel/<CLIP>/vo.js>] [--voice <id>]
                                  [--speed 1.2] [--stability 0.5] [--format mp3_44100_128] [--only CODE,CODE] [--force] [--dry-run]

API key: ELEVENLABS_API_KEY from the environment or the repo's .env (gitignored).
The key is only sent to api.elevenlabs.io — never printed or written anywhere.
Needs a paid plan (library voices over the API, commercial use).

Model: eleven_v4 only (Sept 2026; newest and best — Greek, English and 90+ languages, most
  expressive, best with professional voice clones). It is served by /v1/text-to-dialogue/with-timestamps
  and has no speed setting: --speed is applied afterwards with ffmpeg atempo (pitch kept).
  There are no quality tiers; fidelity = --format: mp3_44100_128 (default, any plan),
  mp3_44100_192 (Creator plan+), wav_44100 (Pro plan+) — the reel export re-encodes the audio anyway.

voices: the account's voices that speak --lang (ElevenLabs "verified_languages"
  / labels), then with --library the public Voice Library for that language
  (ranked by how often others use it — a proxy for quality). --previews downloads
  each voice's sample mp3 into <dir> so you (or the user) can listen before
  choosing. Library voices can be spoken by id without adding them (verified 2026-10-28
  with eleven_v4); `pick --add` copies one into the account and needs a key with that permission.

pick: remembers the voice per client + language in public/<client>/briefs/voice.json
  ({"el": {"voice_id", "name", "speed"?, "stability"?}, "en": {...}}), so every reel of that client
  sounds the same ("speed": 1.2 there = the client's default pace, "stability": 0.35 = a more
  natural, less "TV ad" read; add them by hand). `tts` uses it unless
  --voice is given; no pick and no --voice → the account's best voice for the language.

tts: script = one line per take, "<CODE>  <text>" (same format as select_takes.py
  scripts; blank lines / lines without a code are ignored, e.g. headings). Per line it writes
  <out>/<CODE>.<ext> (+ <CODE>.align.json, the character timing), passing the neighbouring
  lines (≤ 100 chars) as previous_text / future_text so the read flows like one take. Then:
    <out>/vo.json       {CODE: {src, from, to, dur, text, voice_id, sig}} — from/to = where the
                        voice starts / has decayed (measured with _audio.py, like make_takes.py:
                        the files carry trailing silence), dur = to - from
    <subs>/<CODE>.json  subtitle chunks [{start, end, text, words:[{word,start,end}]}]
                        (same shape as make_takes.py) + <subs>/index.js
    --js <file>         `export const VO_DIR = "<client>/clips/<CLIP>/vo"; export const VO = {CODE: {src, from, to, dur}}`
                        — the durations for the composition (public/ is gitignored, src/ is not)
  Composition: import { VO, VO_DIR } from "./vo"; size each scene from VO[code].dur and play it with
  <VoiceTrack dir={VO_DIR} clips={[{ ...VO[code], at: lead }]} />; time on-screen beats to the word starts in subs/.
  Script check first (every run, also --dry-run): digits, acronyms, single letters, «ό,τι», URLs,
  symbols, unclosed tags, over-long lines stop the run before anything is sent (--allow-text-issues
  overrides); unknown tags, Latin words in Greek, «<Name> σου <verb>», breathless sentences and a
  missing final punctuation mark are warnings. Lines that are skipped (unchanged) are checked too.
  Resumable: a line whose text, voice and settings are unchanged is skipped (costs nothing);
  --force re-speaks, --only limits to some codes. --dry-run prints the plan and the character
  cost without calling the API.

Writing the script (ElevenLabs prompting guide + what worked): the script is only heard — the screen
  shows the real spelling.
  - Audio tags in square brackets steer delivery: [excited] [curious] [whispers] [sighs] [laughs]
    [sarcastic] … (best when the voice can already do it; use sparingly). They never reach the subtitles.
  - "..." = a pause, CAPS = stress, "!" = energy; no SSML <break>. A comma only where the voice should
    breathe (Greek «ό,τι» → «ότι», or it pauses inside the word).
  - Expand numbers, years, acronyms and brand names into how they sound: 2005 → «δύο χιλιάδες πέντε»,
    ΠΔΒ → «Πανελλήνιος Διαγωνισμός Βιολογίας», Shopify → «Σόπιφαϊ».
  - Avoid ambiguous clitics («η Σέλι σού απαντά» was read as «η Σέλι σου»): rephrase.
  - Greek «;» is sent as "?" (the voice reads «;» as a semicolon and the question goes flat);
    subtitles keep «;».
  - Stability ≈0.5 = natural; lower = more emotional range, higher = steadier but flatter.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402

API = "https://api.elevenlabs.io"
LANG_NAMES = {"el": ("greek", "el"), "en": ("english", "en")}
CHUNK_WORDS = 3  # subtitle chunk size (words), like make_takes.py
MODEL = "eleven_v4"
TAG_RE = re.compile(r"\[[^\]]*\]")


# ─── API ────────────────────────────────────────────────────────────────────

def api_key() -> str:
    key = os.environ.get("ELEVENLABS_API_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            m = re.match(r"\s*(?:export\s+)?ELEVENLABS_API_KEY\s*=\s*(.*)$", line)
            if m:
                key = m.group(1).strip().strip("'\"")
    if not key:
        sys.exit("✗ ELEVENLABS_API_KEY not set (environment or .env in the repo root)")
    return key


def call(method, path, params=None, body=None, raw=False):
    url = API + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"xi-api-key": api_key(), "Content-Type": "application/json", "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            payload = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:400]
        hint = ""
        if e.code == 402 and "library voices" in detail:
            hint = ("\n  → free plan: Voice Library voices (incl. native Greek ones) need a paid plan; "
                    "use a premade voice for now (`voices --lang en` shows them; multilingual models read Greek with an accent)")
        elif e.code == 401 and "missing the permission" in detail:
            hint = "\n  → give the API key that permission (ElevenLabs → Developers → API Keys)"
        sys.exit(f"✗ ElevenLabs {method} {path} → HTTP {e.code}: {detail}{hint}")
    return payload if raw else json.loads(payload)


def download(url, dest: Path):
    with urllib.request.urlopen(url, timeout=60) as r:
        dest.write_bytes(r.read())


# ─── voices ─────────────────────────────────────────────────────────────────

def speaks(v, lang) -> bool:
    name, code = LANG_NAMES[lang]
    for vl in v.get("verified_languages") or []:
        if (vl.get("language") or "").lower() in (code, name):
            return True
    labels = {k: str(val).lower() for k, val in (v.get("labels") or {}).items()}
    return labels.get("language") in (code, name) or name in labels.get("accent", "") or name in labels.get("description", "")


def account_voices(lang, gender=None):
    voices = call("GET", "/v1/voices")["voices"]
    out = [v for v in voices if speaks(v, lang)]
    if gender:
        out = [v for v in out if (v.get("labels") or {}).get("gender") == gender]
    # cloned/generated/professional voices made for this language first, then premade
    rank = {"professional": 0, "cloned": 1, "generated": 2, "premade": 3}
    return sorted(out, key=lambda v: rank.get(v.get("category"), 4))


def library_voices(lang, gender=None, limit=12):
    params = {"page_size": limit, "language": LANG_NAMES[lang][1], "sort": "cloned_by_count"}
    if gender:
        params["gender"] = gender
    return call("GET", "/v1/shared-voices", params)["voices"]


def cmd_quota(a):
    s = call("GET", "/v1/user/subscription")
    used, lim = s.get("character_count", 0), s.get("character_limit", 0)
    print(f"✓ tier {s.get('tier')}: {used:,} / {lim:,} characters used ({lim - used:,} left)")


def cmd_voices(a):
    prev = Path(a.previews) if a.previews else None
    if prev:
        prev.mkdir(parents=True, exist_ok=True)
    rows = []
    for v in account_voices(a.lang, a.gender):
        lab = v.get("labels") or {}
        rows.append(("account", v["voice_id"], "", v["name"], v.get("category", ""),
                     f"{lab.get('gender', '')} {lab.get('age', '')} {lab.get('accent', '')} {lab.get('use_case', lab.get('description', ''))}",
                     next((vl.get("preview_url") for vl in v.get("verified_languages") or [] if speaks({"verified_languages": [vl]}, a.lang)), None) or v.get("preview_url")))
    if a.library:
        for v in library_voices(a.lang, a.gender, a.limit):
            rows.append(("library", v["voice_id"], v.get("public_owner_id", ""), v["name"], f"used {v.get('cloned_by_count', 0)}×",
                         f"{v.get('gender', '')} {v.get('age', '')} {v.get('accent', '')} {v.get('use_case', '')} — {(v.get('description') or '')[:70]}",
                         v.get("preview_url")))
    if not rows:
        sys.exit(f"✗ no voices for {a.lang}" + ("" if a.library else " in the account — try --library"))
    for src, vid, owner, name, cat, desc, url in rows:
        print(f"{src:8} {vid}  {name[:28]:28} {cat:14} {desc.strip()}" + (f"\n{'':9}add: pick --add {owner} {vid}" if owner else ""))
        if prev and url:
            dest = prev / f"{src}_{re.sub(r'[^A-Za-z0-9]+', '_', name)[:30]}_{vid}.mp3"
            if not dest.exists():
                download(url, dest)
    print(f"✓ {len(rows)} voice(s) for {a.lang}" + (f", previews in {prev}" if prev else ""))


def voice_file(client) -> Path:
    return ROOT / "public" / client / "briefs" / "voice.json"


def cmd_pick(a):
    if a.add:
        name = f"{a.client}-{a.lang}"
        call("POST", f"/v1/voices/add/{a.add}/{a.voice_id}", body={"new_name": name})
        print(f"  added library voice to the account as '{name}'")
    v = call("GET", f"/v1/voices/{a.voice_id}")
    f = voice_file(a.client)
    f.parent.mkdir(parents=True, exist_ok=True)
    cfg = json.loads(f.read_text()) if f.exists() else {}
    cfg[a.lang] = {"voice_id": a.voice_id, "name": v.get("name")}
    f.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n")
    print(f"✓ {a.client} {a.lang} voice = {v.get('name')} ({a.voice_id}) → {f.relative_to(ROOT)}")


# ─── tts ────────────────────────────────────────────────────────────────────

def read_script(path: Path):
    lines = []
    for raw in path.read_text().splitlines():
        m = re.match(r"\s*([A-Z][A-Za-z0-9_]*)\s+(.+)$", raw)
        if not m:
            continue
        text = re.sub(r"\s+", " ", m.group(2)).strip()
        if text:
            lines.append((m.group(1), text))
    if not lines:
        sys.exit(f"✗ no '<CODE>  <text>' lines in {path}")
    return lines


def words_from_alignment(al):
    """Character timings → words [{word, start, end}] (split on whitespace)."""
    words, cur, start, end = [], "", None, None
    for ch, s, e in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if ch.isspace():
            if cur:
                words.append({"word": cur, "start": round(start, 3), "end": round(end, 3)})
            cur, start = "", None
            continue
        if start is None:
            start = s
        cur, end = cur + ch, e
    if cur:
        words.append({"word": cur, "start": round(start, 3), "end": round(end, 3)})
    return words


def chunk(words, lang):
    out = []
    for i in range(0, len(words), CHUNK_WORDS):
        ws = [dict(w) for w in words[i:i + CHUNK_WORDS]]
        if lang == "el":
            for w in ws:
                w["word"] = w["word"].replace("?", ";")
        out.append({"start": ws[0]["start"], "end": ws[-1]["end"], "text": " ".join(w["word"] for w in ws), "words": ws})
    return out


def speech_span(mp3: Path):
    """(from, to) seconds: voice onset minus a pad, and where the last syllable has decayed plus a pad."""
    import _audio as A
    db = A.file_envelope(mp3)
    lv = A.Levels(db)
    regions = A.voice_regions(db, lv)
    length = round(len(db) * A.HOP, 2)
    if not regions:
        return 0.0, length
    return A.cut_before(db, lv, regions[0][0]), min(length, A.cut_after(db, lv, regions[-1][1]))


def resolve_voice(a, offline=False):
    if a.voice:
        return a.voice, "--voice"
    f = voice_file(a.client)
    if f.exists():
        cfg = json.loads(f.read_text()).get(a.lang)
        if cfg:
            return cfg["voice_id"], f"{cfg.get('name')} (briefs/voice.json)"
    if offline:
        return "?", "none picked yet (tts would use the account's best voice for the language)"
    cands = account_voices(a.lang, a.gender)
    if not cands:
        sys.exit(f"✗ no {a.lang} voice in the account — run `voices --lang {a.lang} --library`, then `pick`")
    v = cands[0]
    return v["voice_id"], f"{v['name']} (auto: account's best {a.lang} voice — `pick` one to fix it)"


# ─── script check (runs before every tts / dry run) ─────────────────────────

# ElevenLabs prompting guide (v4); other tags may work, less reliably.
KNOWN_TAGS = {"laughs", "laughs harder", "starts laughing", "wheezing", "whispers", "sighs", "exhales", "sarcastic",
              "curious", "excited", "crying", "snorts", "mischievously", "gunshot", "applause", "clapping", "explosion",
              "swallows", "gulps", "sings", "woo"}
MAX_LINE_CHARS = 2000  # text-to-dialogue: keep a request at or below 2,000 characters
GREEK_UPPER = "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩΆΈΉΊΌΎΏ"


def check_script(lines, lang):
    """Problems that make the voice mispronounce or that the API rejects → (errors, warnings).
    Errors stop tts before anything is sent (--allow-text-issues overrides); warnings are printed."""
    errors, warnings = [], []
    seen = set()
    for code, text in lines:
        e = lambda msg: errors.append(f"{code}: {msg}")
        w = lambda msg: warnings.append(f"{code}: {msg}")
        if code in seen:
            e("duplicate code")
        seen.add(code)
        if text.count("[") != text.count("]"):
            e("unbalanced [ ] — audio tags must be closed")
        for tag in TAG_RE.findall(text):
            name = tag[1:-1].strip().lower()
            if not name:
                e("empty []")
            elif name not in KNOWN_TAGS and not re.fullmatch(r"strong .+ accent", name):
                w(f"{tag} is not in the documented tag list — may be ignored or read aloud; listen to it")
        body = TAG_RE.sub(" ", text)
        if len(body) > MAX_LINE_CHARS:
            e(f"{len(body)} characters — split the line (max {MAX_LINE_CHARS} per request)")
        if m := re.findall(r"\d+(?:[.,:]\d+)*", body):
            e(f"digits {', '.join(m)} — write numbers/years/times in words (2005 → «δύο χιλιάδες πέντε»)")
        if m := re.findall(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:gr|com|net|org|io|eu)\b|\S+@\S+", body):
            e(f"{', '.join(m)} — URLs/emails are read letter by letter; say it in words or show it on screen only")
        if m := re.findall(r"[%€$&@#/+=<>_*]", body):
            e(f"symbol(s) {' '.join(sorted(set(m)))} — write them as words")
        if lang == "el":
            if m := re.findall(rf"(?<![\w])[{GREEK_UPPER}]{{2,}}(?![\w])", body):
                e(f"acronym(s) {', '.join(m)} — write them out (ΠΔΒ → «Πανελλήνιος Διαγωνισμός Βιολογίας»)")
            if m := re.findall(rf"(?:Θέμα|Θέματος|θέμα|τάξη|ομάδα|Ομάδα|κεφάλαιο)\s+([{GREEK_UPPER}A-Z])\b", body):
                e(f"single letter(s) {', '.join(m)} — write the letter's name (Α → «Άλφα»)")
            if re.search(r"\bό,\s?τι\b", body):
                e("«ό,τι» — the comma makes her pause inside the word; write «ότι» (the script is only heard)")
            if m := re.findall(r"\b[A-Za-z][A-Za-z'-]+\b", body):
                w(f"Latin word(s) {', '.join(dict.fromkeys(m))} — brand names read best spelled as they sound (Shopify → «Σόπιφαϊ»)")
            if re.search(r"\b[{0}][α-ωάέήίόύώϊϋΐΰ]+\s+σο[υύ]\s+[α-ωάέήίόύώ]+(?:ει|εί|ά|άει|ουν|ει)\b".format(GREEK_UPPER), body):
                w("«<Name> σου/σού <verb>» — the voice may read it as «<Name> σου» (possessive); rephrase")
        else:
            if m := re.findall(r"\b[A-Z]{2,}\b", body):
                w(f"acronym(s) {', '.join(m)} — spelled letter by letter; write them out if they should be words")
        for part in re.split(r"[.!?;…]", body):
            if len(part.split()) > 22 and "," not in part:
                w("a sentence of 20+ words without a comma — give her a place to breathe")
                break
        if not re.search(r"[.!?;…]\s*$", body.strip()):
            w("no closing punctuation — the line may end mid-intonation")
    return errors, warnings


def cmd_tts(a):
    lines = read_script(Path(a.script))
    if a.only:
        keep = set(a.only.split(","))
        todo_codes = keep
    else:
        todo_codes = {c for c, _ in lines}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    index_f = out / "vo.json"
    index = json.loads(index_f.read_text()) if index_f.exists() else {}
    voice_id, how = resolve_voice(a, offline=a.dry_run)
    f = voice_file(a.client)
    saved = json.loads(f.read_text()).get(a.lang, {}) if f.exists() else {}
    if a.speed is None:
        a.speed = saved.get("speed", 1.0)
    if a.stability is None:
        a.stability = saved.get("stability", 0.5)
    ext = "wav" if a.format.startswith("wav") else "mp3"
    settings = {"stability": a.stability, "similarity": a.similarity}
    spoken = (lambda t: re.sub(r"[;\u037e]", "?", t)) if a.lang == "el" else (lambda t: t)
    sig = lambda text: hashlib.sha1(json.dumps([spoken(text), voice_id, MODEL, settings, a.speed, a.format],
                                               ensure_ascii=False).encode()).hexdigest()[:12]

    errors, warnings = check_script([(c, t) for c, t in lines if c in todo_codes], a.lang)
    for m in warnings:
        print(f"  ⚠ {m}")
    for m in errors:
        print(f"  ✗ {m}")
    if errors and not a.allow_text_issues:
        sys.exit(f"✗ script check: {len(errors)} problem(s) — fix the script (or --allow-text-issues); nothing was sent")
    print(f"  script check: {'OK' if not (errors or warnings) else f'{len(errors)} error(s), {len(warnings)} warning(s)'}")

    plan = [(i, c, t) for i, (c, t) in enumerate(lines)
            if c in todo_codes and (a.force or index.get(c, {}).get("sig") != sig(t) or not (out / f"{c}.{ext}").exists())]
    chars = sum(len(t) for _, _, t in plan)
    print(f"  voice: {how}\n  {MODEL} · {a.format} · speed {a.speed} · {len(plan)}/{len(lines)} line(s) to speak · {chars} characters")
    if a.dry_run:
        for _, c, t in plan:
            print(f"  {c:6} {t}")
        print("✓ dry run — nothing sent")
        return

    for i, code, text in plan:
        body = {"inputs": [{"text": spoken(text), "voice_id": voice_id}], "model_id": MODEL, "language_code": a.lang, "settings": settings}
        if i > 0:
            body["previous_text"] = spoken(lines[i - 1][1])[-100:]
        if i + 1 < len(lines):
            body["future_text"] = spoken(lines[i + 1][1])[:100]
        r = call("POST", "/v1/text-to-dialogue/with-timestamps", {"output_format": a.format}, body)
        al = r.get("alignment") or r.get("normalized_alignment")
        clip = out / f"{code}.{ext}"
        clip.write_bytes(base64.b64decode(r["audio_base64"]))
        if abs(a.speed - 1) > 1e-3:  # v4 has no speed setting: pitch-preserving tempo change
            tmp = clip.with_suffix(f".tmp.{ext}")
            enc = ["-b:a", f"{a.format.split('_')[2]}k"] if ext == "mp3" else []
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-filter:a", f"atempo={a.speed}", *enc, str(tmp)], check=True)
            tmp.replace(clip)
            for k in ("character_start_times_seconds", "character_end_times_seconds"):
                al[k] = [round(t / a.speed, 3) for t in al[k]]
        (out / f"{code}.align.json").write_text(json.dumps(al, ensure_ascii=False))
        index[code] = {"src": clip.name, "text": text, "voice_id": voice_id, "sig": sig(text)}
        print(f"  {code:6} {text[:70]}")
    # keep script order; (re)measure every clip — local and cheap, so old entries get from/to too
    index = {c: index[c] for c, _ in lines if c in index and (out / index[c]["src"]).exists()}
    for v in index.values():
        start, end = speech_span(out / v["src"])
        v.update({"from": start, "to": end, "dur": round(end - start, 2)})
    index_f.write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n")

    if a.js:
        rel = out.resolve().relative_to((ROOT / "public").resolve()).as_posix()
        vo = {c: {k: v[k] for k in ("src", "from", "to", "dur")} for c, v in index.items()}
        Path(a.js).write_text(f"// Generated by tools/video/voiceover.py — voice-over clips in public/{rel} (durations in seconds).\n"
                              f"export const VO_DIR = {json.dumps(rel)};\n"
                              f"export const VO = {json.dumps(vo, ensure_ascii=False)};\n")
    if a.subs:
        subs = Path(a.subs)
        subs.mkdir(parents=True, exist_ok=True)
        for code in index:
            al_f = out / f"{code}.align.json"
            if al_f.exists():
                words = [w for w in words_from_alignment(json.loads(al_f.read_text())) if not TAG_RE.fullmatch(w["word"])]
                if words:  # ElevenLabs stretches the last word over the trailing silence
                    words[-1]["end"] = min(words[-1]["end"], index[code]["to"])
                (subs / f"{code}.json").write_text(json.dumps(chunk(words, a.lang), ensure_ascii=False, indent=1) + "\n")
        codes = [p.stem for p in sorted(subs.glob("*.json"))]
        (subs / "index.js").write_text("// Generated by tools/video/voiceover.py / make_takes.py — one subtitle file per code.\n"
                                       + "".join(f'import {c} from "./{c}.json";\n' for c in codes)
                                       + f"export const SUBS = {{ {', '.join(codes)} }};\n")
    total = sum(v["dur"] for v in index.values())
    print(f"✓ {len(plan)} line(s) spoken, {len(index)} in {index_f.relative_to(ROOT) if index_f.is_relative_to(ROOT) else index_f} ({total:.1f}s total)"
          + (f", subs in {a.subs}" if a.subs else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("quota", help="characters used / left this month")
    v = sub.add_parser("voices", help="voices that speak a language")
    v.add_argument("--lang", choices=LANG_NAMES, required=True)
    v.add_argument("--gender", choices=["female", "male"])
    v.add_argument("--library", action="store_true", help="also search the public Voice Library")
    v.add_argument("--limit", type=int, default=12)
    v.add_argument("--previews", help="download preview mp3s into this dir")
    p = sub.add_parser("pick", help="remember a client's voice per language")
    p.add_argument("--client", required=True)
    p.add_argument("--lang", choices=LANG_NAMES, required=True)
    p.add_argument("voice_id")
    p.add_argument("--add", metavar="PUBLIC_OWNER_ID", help="add this Voice Library voice to the account first")
    t = sub.add_parser("tts", help="speak a script into per-line mp3s + subtitles")
    t.add_argument("--client", required=True)
    t.add_argument("--lang", choices=LANG_NAMES, required=True)
    t.add_argument("--script", required=True)
    t.add_argument("--out", required=True)
    t.add_argument("--subs")
    t.add_argument("--js", help="write VO_DIR + VO durations as an ES module for the composition")
    t.add_argument("--voice")
    t.add_argument("--gender", choices=["female", "male"])
    t.add_argument("--speed", type=float, help="default: the client's voice.json \"speed\", else 1.0")
    t.add_argument("--stability", type=float, help="default: the client's voice.json \"stability\", else 0.5 (lower = more natural range)")
    t.add_argument("--similarity", type=float, default=0.75)
    t.add_argument("--format", default="mp3_44100_128", help="mp3_44100_128 | mp3_44100_192 (Creator+) | wav_44100 (Pro+)")
    t.add_argument("--only")
    t.add_argument("--force", action="store_true")
    t.add_argument("--dry-run", action="store_true")
    t.add_argument("--allow-text-issues", action="store_true", help="speak even if the script check finds errors")
    a = ap.parse_args()
    {"quota": cmd_quota, "voices": cmd_voices, "pick": cmd_pick, "tts": cmd_tts}[a.cmd](a)


if __name__ == "__main__":
    main()
