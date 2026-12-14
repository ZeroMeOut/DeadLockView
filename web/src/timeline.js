// Timeline queries: interpolated player state and "state at time t" for events.
// Format: see parser/build_timeline.py (format_version 1).

const TELEPORT_UNITS = 2000; // a jump bigger than this between two samples is a teleport/respawn: snap

/** Largest index i with arr[i] <= value (or -1). arr must be sorted ascending. */
export function bisectRight(arr, value, key = (v) => v) {
  let lo = 0;
  let hi = arr.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (key(arr[mid]) <= value) lo = mid + 1;
    else hi = mid;
  }
  return lo - 1;
}

const lerp = (a, b, f) => a + (b - a) * f;
const lerpAngle = (a, b, f) => a + ((((b - a) % 360) + 540) % 360 - 180) * f;

export class Timeline {
  constructor(data) {
    this.data = data;
    this.header = data.header;
    this.players = data.players;
    this.ticks = data.samples.ticks;
    this.tracks = data.samples.tracks;
    this.rate = data.header.tick_rate;
    this.startTick = this.ticks[0];
    this.endTick = this.ticks[this.ticks.length - 1];
    this.kills = data.events.kills;
    this.objectives = data.objectives;

    // Per-objective sorted HP history for quick lookups.
    this.objectiveHistory = this.objectives.map(() => []);
    for (const e of data.events.objectives) this.objectiveHistory[e.o].push(e);
  }

  /** Match clock seconds (0 = game start; negative = pregame). */
  matchSeconds(tick) {
    return (tick - (this.header.game_start_tick ?? 0)) / this.rate;
  }

  /** Interpolated state of player p at a (fractional) tick, or null if there's no sample. */
  playerAt(p, tick) {
    const tr = this.tracks[p];
    const i = Math.max(0, bisectRight(this.ticks, tick));
    const j = Math.min(i + 1, this.ticks.length - 1);
    if (tr.x[i] == null) return null; // pawn doesn't exist right now: hide

    const span = this.ticks[j] - this.ticks[i];
    const f = span > 0 ? Math.min(1, Math.max(0, (tick - this.ticks[i]) / span)) : 0;

    // No next sample, or a teleport/respawn between the two: don't slide, hold one sample.
    let a = i;
    let b = j;
    if (tr.x[j] == null) {
      b = i;
    } else if (Math.hypot(tr.x[j] - tr.x[i], tr.y[j] - tr.y[i]) > TELEPORT_UNITS) {
      a = b = f < 0.5 ? i : j;
    }
    return {
      x: lerp(tr.x[a], tr.x[b], f),
      y: lerp(tr.y[a], tr.y[b], f),
      z: lerp(tr.z[a], tr.z[b], f),
      yaw: lerpAngle(tr.yaw[a], tr.yaw[b], f),
      pitch: lerp(tr.pitch[a], tr.pitch[b], f),
      hp: tr.hp[a],
      maxHp: tr.max_hp[a],
      alive: tr.alive[a] === 1,
    };
  }

  /** K/D/A per player index, counting kills up to tick. */
  scoreAt(tick) {
    const score = this.players.map(() => ({ k: 0, d: 0, a: 0 }));
    const n = bisectRight(this.kills, tick, (e) => e.t) + 1;
    for (let i = 0; i < n; i++) {
      const e = this.kills[i];
      if (e.attacker != null) score[e.attacker].k++;
      if (e.victim != null) score[e.victim].d++;
      for (const a of e.assisters) if (a != null) score[a].a++;
    }
    return score;
  }

  /** Kills in (tick - windowSec, tick], newest first. */
  recentKills(tick, windowSec) {
    const end = bisectRight(this.kills, tick, (e) => e.t);
    const out = [];
    for (let i = end; i >= 0 && this.kills[i].t > tick - windowSec * this.rate; i--) out.push(this.kills[i]);
    return out;
  }

  /** Latest {hp, max_hp, phase} of objective o at tick, or null if it doesn't exist yet. */
  objectiveAt(o, tick) {
    const h = this.objectiveHistory[o];
    const i = bisectRight(h, tick, (e) => e.t);
    return i >= 0 ? h[i] : null;
  }
}
