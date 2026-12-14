import "./style.css";
import { MinimapRenderer, TEAM_COLORS } from "./render2d.js";
import { Timeline } from "./timeline.js";

const $ = (sel) => document.querySelector(sel);
const status = $("#status");
const playBtn = $("#play");
const clock = $("#clock");
const scrubber = $("#scrubber");

const KILLFEED_SECONDS = 10;
const UI_UPDATE_MS = 100;

const state = { tick: 0, playing: false, speed: 1, selected: null };

function fmtClock(seconds) {
  const sign = seconds < 0 ? "-" : "";
  const s = Math.floor(Math.abs(seconds));
  return `${sign}${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

async function getJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`could not load ${url}`));
    img.src = url;
  });
}

/** Minimap for the replay's game version: exact match, else closest older, else the oldest we have. */
function pickMinimapVersion(available, gameVersion) {
  if (!available.length) return null;
  const older = available.filter((v) => v <= gameVersion);
  return older.length ? older[older.length - 1] : available[0];
}

async function main() {
  const params = new URLSearchParams(location.search);
  const matches = await getJson("/api/timelines");
  const matchId = Number(params.get("match")) || matches[0];
  if (!matchId) {
    status.textContent = "No timelines found. Run: python parser/build_timeline.py data/demos/<id>.dem";
    return;
  }

  status.textContent = `Loading match ${matchId}…`;
  const tl = new Timeline(await getJson(`/timelines/${matchId}.json`));
  const h = tl.header;

  const renderer = new MinimapRenderer($("#map"));
  const version = pickMinimapVersion(await getJson("/api/minimaps"), h.game_version);
  if (version) {
    const meta = await getJson(`/minimap/${version}/map.json`);
    renderer.setMap(await loadImage(`/minimap/${version}/${meta.local_images.minimap}`), meta.radius);
    if (version !== h.game_version) console.warn(`minimap v${version} used for replay v${h.game_version}`);
  } else {
    console.warn("No minimap found. Run: python tools/fetch_minimap.py --from-timeline data/timelines/<id>.json");
  }
  status.textContent = "";

  $("#match-info").textContent =
    `Match ${h.match_id} · ${h.map} · v${h.game_version}${version && version !== h.game_version ? ` (map v${version})` : ""} · ${h.duration_clock}`;

  // --- Scoreboard (built once, updated in place) ---
  const rows = [];
  const teamKills = {};
  const board = $("#scoreboard");
  for (const team of [2, 3]) {
    const box = document.createElement("section");
    box.className = "team";
    box.style.setProperty("--c", TEAM_COLORS[team]);
    const title = document.createElement("h3");
    const won = h.winning_team === team ? " 🏆" : "";
    title.innerHTML = `<span>${tl.data.teams[team] ?? `Team ${team}`}${won}</span><span class="tk"></span>`;
    teamKills[team] = title.querySelector(".tk");
    box.append(title);
    for (const pl of tl.players.filter((x) => x.team === team)) {
      const row = document.createElement("div");
      row.className = "row";
      row.innerHTML = `<div><div class="hero"></div><div class="name"></div></div><div class="kda"></div><div class="hp"><div></div></div>`;
      row.querySelector(".hero").textContent = pl.hero ?? `Hero ${pl.hero_id}`;
      row.querySelector(".name").textContent = pl.name;
      row.addEventListener("click", () => select(state.selected === pl.p ? null : pl.p));
      box.append(row);
      rows[pl.p] = { row, kda: row.querySelector(".kda"), hp: row.querySelector(".hp > div") };
    }
    board.append(box);
  }

  const heroLabel = (p) => {
    if (p == null) return "<i>world</i>";
    const pl = tl.players[p];
    return `<b style="color:${TEAM_COLORS[pl.team]}">${pl.hero ?? pl.hero_id}</b>`;
  };

  let lastFeedKey = "";
  function updateUi() {
    const score = tl.scoreAt(state.tick);
    const totals = { 2: 0, 3: 0 };
    tl.players.forEach((pl, p) => {
      const s = score[p];
      totals[pl.team] = (totals[pl.team] ?? 0) + s.k;
      const r = rows[p];
      r.kda.textContent = `${s.k}/${s.d}/${s.a}`;
      const st = tl.playerAt(p, state.tick);
      const dead = !st || !st.alive;
      r.row.classList.toggle("dead", dead);
      r.row.classList.toggle("selected", state.selected === p);
      r.hp.style.width = st && st.maxHp && !dead ? `${(100 * Math.max(0, st.hp)) / st.maxHp}%` : "0%";
    });
    for (const team of [2, 3]) teamKills[team].textContent = `${totals[team]} kills`;

    const recent = tl.recentKills(state.tick, KILLFEED_SECONDS);
    const key = recent.map((k) => k.t).join(",");
    if (key !== lastFeedKey) {
      lastFeedKey = key;
      $("#killfeed").innerHTML = recent
        .slice(0, 6)
        .map((k) => {
          const assists = k.assisters.length ? ` <small>+${k.assisters.map(heroLabel).join(", ")}</small>` : "";
          return `<div class="kill"><span class="t">${fmtClock(tl.matchSeconds(k.t))}</span>${heroLabel(k.attacker)} ✕ ${heroLabel(k.victim)}${assists}</div>`;
        })
        .join("");
    }
  }

  // --- Controls ---
  scrubber.min = tl.startTick;
  scrubber.max = tl.endTick;
  state.tick = h.game_start_tick ?? tl.startTick;
  // ?t=<match seconds> jumps to a moment, ?p=<player index> selects a player
  if (params.has("t")) state.tick = (h.game_start_tick ?? 0) + Number(params.get("t")) * tl.rate;
  if (params.has("p")) state.selected = Number(params.get("p"));

  function setPlaying(on) {
    state.playing = on;
    playBtn.textContent = on ? "❚❚" : "▶";
    playBtn.setAttribute("aria-label", on ? "Pause" : "Play");
  }
  function seek(tick) {
    state.tick = Math.min(tl.endTick, Math.max(tl.startTick, tick));
  }
  function select(p) {
    state.selected = p;
  }
  function setSpeed(speed) {
    state.speed = speed;
    for (const b of document.querySelectorAll("#speeds button")) b.classList.toggle("active", Number(b.dataset.speed) === speed);
  }

  playBtn.addEventListener("click", () => {
    if (!state.playing && state.tick >= tl.endTick) seek(tl.startTick);
    setPlaying(!state.playing);
  });
  let dragging = false;
  scrubber.addEventListener("pointerdown", () => (dragging = true));
  window.addEventListener("pointerup", () => (dragging = false));
  window.addEventListener("pointercancel", () => (dragging = false));
  scrubber.addEventListener("input", () => seek(Number(scrubber.value)));
  for (const b of document.querySelectorAll("#speeds button")) b.addEventListener("click", () => setSpeed(Number(b.dataset.speed)));

  window.addEventListener("keydown", (e) => {
    if (e.target instanceof HTMLInputElement && e.key !== " ") return;
    if (e.key === " ") {
      e.preventDefault();
      playBtn.click();
    } else if (e.key === "ArrowRight") seek(state.tick + 5 * tl.rate);
    else if (e.key === "ArrowLeft") seek(state.tick - 5 * tl.rate);
    else if (["1", "2", "4", "8"].includes(e.key)) setSpeed(Number(e.key));
    else if (e.key === "Escape") select(null);
  });

  $("#map").addEventListener("click", (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    select(renderer.pick(tl, state.tick, e.clientX - rect.left, e.clientY - rect.top));
  });

  // --- Main loop ---
  let last = performance.now();
  let lastUi = 0;
  function frame(now) {
    try {
      step(now);
    } catch (err) {
      console.error(err);
      status.textContent = `Render error: ${err.message}`;
      return; // stop the loop rather than spamming errors
    }
    requestAnimationFrame(frame);
  }
  function step(now) {
    const dt = Math.min(0.25, (now - last) / 1000);
    last = now;
    if (state.playing) {
      seek(state.tick + dt * tl.rate * state.speed);
      if (state.tick >= tl.endTick) setPlaying(false);
    }
    renderer.draw(tl, state.tick, state.selected);
    clock.textContent = fmtClock(tl.matchSeconds(state.tick));
    if (!dragging) scrubber.value = String(Math.round(state.tick));
    if (now - lastUi > UI_UPDATE_MS) {
      lastUi = now;
      updateUi();
    }
  }
  requestAnimationFrame(frame);
}

main().catch((err) => {
  console.error(err);
  status.textContent = `Error: ${err.message}`;
});
