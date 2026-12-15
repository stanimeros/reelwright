// Timeline: turn a list of shots (source in/out in seconds) into frame
// positions. Shots play back to back; `gapF` overlaps (negative) or spaces them.
//
//   const { shots, total } = buildTimeline([{ src, from: 0.4, to: 3.2, speed: 1.08 }, ...], { fps: 30 });
//   shots[i].startF / .durF are ready for <Sequence from durationInFrames>.
//
// Frame math is the same everywhere (check_cuts.py mirrors it):
//   durF = round((to - from) / speed * fps), startFrom = round(from * fps).
//
// Pause cuts: a shot with `cuts: [[a, b], ...]` (source seconds, written by
// make_takes.py) is split into parts that play back to back — from→a, b→…→to.
// Every part is its own shot ({ ...shot, from, to, part: i }); group them
// back with groupShots(shots, (s) => s.code) and map word times with srcFrame().
export function shotFrames(shot, fps, defaultSpeed = 1) {
  const speed = shot.speed ?? defaultSpeed;
  if (shot.durF != null) return { speed, durF: shot.durF };
  if (shot.dur != null) return { speed, durF: Math.round(shot.dur * fps) }; // photos / cards
  return { speed, durF: Math.round(((shot.to - shot.from) / speed) * fps) };
}

export function splitCuts(shot) {
  // `trims` (find_flaws held sounds, cut inside a held vowel on purpose) play exactly like `cuts`
  const gaps = [...(shot.cuts ?? []), ...(shot.trims ?? [])].sort((a, b) => a[0] - b[0]);
  if (!gaps.length || shot.from == null) return [shot];
  const edges = [shot.from, ...gaps.flat(), shot.to];
  const parts = [];
  for (let i = 0; i < edges.length; i += 2) parts.push({ ...shot, from: edges[i], to: edges[i + 1], part: i / 2, parts: edges.length / 2 });
  return parts;
}

export function buildTimeline(list, { fps = 30, speed = 1, gapF = 0, startF = 0 } = {}) {
  const shots = [];
  let cursor = startF;
  for (const s of list.flatMap(splitCuts)) {
    const { speed: sp, durF } = shotFrames(s, fps, speed);
    shots.push({ ...s, speed: sp, startF: cursor, durF });
    cursor += durF + gapF;
  }
  return { shots, total: Math.max(1, cursor - gapF) };
}

// Group consecutive shots under one label (e.g. one visual spanning a pair of
// takes): returns [{ key, startF, durF, parts: [shot...], splits: [frame offsets of later parts] }].
export function groupShots(shots, keyOf) {
  const groups = [];
  for (const s of shots) {
    const k = keyOf(s);
    const g = groups.at(-1);
    if (g && g.key === k) {
      g.splits.push(s.startF - g.startF);
      g.parts.push(s);
      g.durF = s.startF + s.durF - g.startF;
    } else {
      groups.push({ key: k, startF: s.startF, durF: s.durF, parts: [s], splits: [] });
    }
  }
  return groups;
}

// Frame (relative to parts[0].startF) where source time `t` (s) plays inside
// a run of parts of one take (pause-cut parts from buildTimeline, or a single
// shot). Times inside a cut snap to the next part's start.
export function srcFrame(parts, t, fps) {
  const base = parts[0].startF ?? 0;
  const p = parts.find((q) => t < q.to) ?? parts.at(-1);
  const into = Math.max(0, t - p.from);
  return (p.startF ?? 0) - base + Math.round((into / (p.speed ?? 1)) * fps);
}

