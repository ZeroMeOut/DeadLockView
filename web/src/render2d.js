// Canvas 2D minimap renderer.
import { worldToMinimap, yawToScreenDir } from "./coords.js";

export const TEAM_COLORS = { 2: "#f2a93b", 3: "#4f8cff", 4: "#59d08b" };
const DEAD = "#8b90a0";

const OBJECTIVE_STYLE = {
  patron: { size: 0.03, shape: "circle" },
  shrine: { size: 0.018, shape: "diamond" },
  walker: { size: 0.022, shape: "square" },
  barracks: { size: 0.014, shape: "square" },
  mid_boss: { size: 0.024, shape: "circle" },
};

export class MinimapRenderer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.image = null;
    this.radius = 10752;
    this.layout = { ox: 0, oy: 0, size: 1 };
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
  }

  setMap(image, radius) {
    this.image = image;
    this.mapLayer = null;
    this.radius = radius;
  }

  resize() {
    const dpr = window.devicePixelRatio || 1;
    const { clientWidth: w, clientHeight: h } = this.canvas;
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.dpr = dpr;
    const size = Math.min(w, h) * 0.98;
    this.layout = { ox: (w - size) / 2, oy: (h - size) / 2, size };
  }

  /** Pre-render the minimap once per size: walls light grey, floor dark, outside the map transparent. */
  buildMapLayer(px) {
    const s = Math.max(1, Math.round(px));
    const layer = document.createElement("canvas");
    layer.width = layer.height = s;
    const c = layer.getContext("2d");
    // Wall colour only where the map is (floor silhouette grown by a few pixels), so the outside stays dark.
    const grow = Math.max(2, Math.round(s / 200));
    for (let a = 0; a < 16; a++) {
      const t = (a / 16) * Math.PI * 2;
      c.drawImage(this.image, Math.cos(t) * grow, Math.sin(t) * grow, s, s);
    }
    c.globalCompositeOperation = "source-in";
    c.fillStyle = "#6b7285";
    c.fillRect(0, 0, s, s);
    c.globalCompositeOperation = "source-over";
    c.drawImage(this.image, 0, 0, s, s);
    return layer;
  }

  /** World (x, y) -> CSS pixels on the canvas. */
  toScreen(x, y) {
    const [u, v] = worldToMinimap(x, y, this.radius);
    const { ox, oy, size } = this.layout;
    return [ox + u * size, oy + v * size];
  }

  draw(timeline, tick, selected) {
    const { ctx, dpr } = this;
    const { ox, oy, size } = this.layout;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    if (this.image) {
      // The minimap is semi-transparent black floor with transparent walls: a light layer underneath
      // makes the walls readable.
      if (!this.mapLayer || this.mapLayer.width !== Math.round(size * dpr)) this.mapLayer = this.buildMapLayer(size * dpr);
      ctx.drawImage(this.mapLayer, ox, oy, size, size);
    }

    this.drawObjectives(timeline, tick, size);

    const r = Math.max(7, size * 0.016);
    let selectedState = null;
    timeline.players.forEach((pl, p) => {
      const s = timeline.playerAt(p, tick);
      if (!s) return;
      if (p === selected) selectedState = s;
      else this.drawHero(pl, s, r, false);
    });
    if (selectedState) this.drawHero(timeline.players[selected], selectedState, r, true);
  }

  drawObjectives(timeline, tick, size) {
    const { ctx } = this;
    timeline.objectives.forEach((o, i) => {
      const st = timeline.objectiveAt(i, tick);
      if (!st) return;
      const alive = st.hp > 0;
      if (o.type === "mid_boss" && !alive) return;
      const style = OBJECTIVE_STYLE[o.type] ?? { size: 0.015, shape: "square" };
      const half = (style.size * size) / 2;
      const [x, y] = this.toScreen(o.pos[0], o.pos[1]);

      ctx.globalAlpha = alive ? 1 : 0.35;
      ctx.fillStyle = alive ? TEAM_COLORS[o.team] ?? "#ccc" : DEAD;
      ctx.strokeStyle = "#000";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      if (style.shape === "circle") ctx.arc(x, y, half, 0, Math.PI * 2);
      else if (style.shape === "diamond") {
        ctx.moveTo(x, y - half);
        ctx.lineTo(x + half, y);
        ctx.lineTo(x, y + half);
        ctx.lineTo(x - half, y);
        ctx.closePath();
      } else ctx.rect(x - half, y - half, half * 2, half * 2);
      ctx.fill();
      ctx.stroke();

      // HP ring for damaged, alive objectives
      if (alive && st.max_hp && st.hp < st.max_hp) {
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(x, y, half + 4, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * st.hp) / st.max_hp);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    });
  }

  drawHero(pl, s, r, isSelected) {
    const { ctx } = this;
    const [x, y] = this.toScreen(s.x, s.y);
    const color = TEAM_COLORS[pl.team] ?? "#ccc";

    if (!s.alive) {
      ctx.strokeStyle = DEAD;
      ctx.lineWidth = 2;
      const d = r * 0.6;
      ctx.beginPath();
      ctx.moveTo(x - d, y - d);
      ctx.lineTo(x + d, y + d);
      ctx.moveTo(x + d, y - d);
      ctx.lineTo(x - d, y + d);
      ctx.stroke();
      return;
    }

    // facing wedge
    const [dx, dy] = yawToScreenDir(s.yaw);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(x + dx * r * 1.9, y + dy * r * 1.9);
    ctx.lineTo(x - dy * r * 0.75, y + dx * r * 0.75);
    ctx.lineTo(x + dy * r * 0.75, y - dx * r * 0.75);
    ctx.closePath();
    ctx.fill();

    // body
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.lineWidth = isSelected ? 3 : 1.5;
    ctx.strokeStyle = isSelected ? "#fff" : "#000";
    ctx.stroke();

    // hero initials
    ctx.fillStyle = "#111";
    ctx.font = `700 ${Math.round(r * 0.95)}px system-ui, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(heroShort(pl), x, y + 0.5);

    // health bar
    if (s.maxHp) {
      const w = r * 2.2;
      ctx.fillStyle = "#000a";
      ctx.fillRect(x - w / 2, y + r + 3, w, 3);
      ctx.fillStyle = s.hp / s.maxHp > 0.3 ? "#7be07b" : "#ff5a5a";
      ctx.fillRect(x - w / 2, y + r + 3, (w * Math.max(0, s.hp)) / s.maxHp, 3);
    }

    if (isSelected) {
      ctx.font = "600 12px system-ui, sans-serif";
      ctx.fillStyle = "#fff";
      ctx.textBaseline = "bottom";
      ctx.fillText(pl.name, x, y - r - 4);
    }
  }

  /** Index of the player drawn nearest to CSS point (px, py), within maxDist pixels. */
  pick(timeline, tick, px, py, maxDist = 28) {
    let best = null;
    let bestD = maxDist;
    timeline.players.forEach((_, p) => {
      const s = timeline.playerAt(p, tick);
      if (!s) return;
      const [x, y] = this.toScreen(s.x, s.y);
      const d = Math.hypot(x - px, y - py);
      if (d < bestD) {
        bestD = d;
        best = p;
      }
    });
    return best;
  }
}

export function heroShort(pl) {
  return (pl.hero ?? `#${pl.hero_id}`).slice(0, 2);
}
