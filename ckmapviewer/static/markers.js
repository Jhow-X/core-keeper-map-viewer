// Points of interest on the map: icons per category, grouped into a count
// where they would overlap, labels for named places, hit testing.

export const STYLES = {
  core: { color: "#f2b33d", icon: "gem" },
  boss: { color: "#e5534b", icon: "crown" },
  place: { color: "#e8d5ae", icon: "flag" },
  waypoint: { color: "#58c4e8", icon: "ring" },
  merchant: { color: "#86d06a", icon: "coin" },
  marker: { color: "#ff8ccf", icon: "pin" },
  player: { color: "#f4f1ea", icon: "person" },
  chest: { color: "#cf8a48", icon: "chest" },
  station: { color: "#a8b4c4", icon: "anvil" },
  ore: { color: "#b98cff", icon: "rock" },
  curiosity: { color: "#f3e26a", icon: "star" },
};

// 16x16 glyphs, drawn dark on the coloured badge.
const ICONS = Object.fromEntries(Object.entries({
  gem: "M8 2 L13 6.5 L8 14 L3 6.5 Z M5.5 6.5 H10.5",
  crown: "M3 12 L3 5 L6 8 L8 3.5 L10 8 L13 5 L13 12 Z",
  flag: "M4 14 V2.5 M4 3 H12 L10 5.5 L12 8 H4",
  ring: "M8 2.5 A5.5 5.5 0 1 1 7.99 2.5 Z M8 5.5 A2.5 2.5 0 1 0 8.01 5.5 Z",
  coin: "M8 2.5 A5.5 5.5 0 1 1 7.99 2.5 Z M8 5 V11 M6 6.5 H9.5 M6.5 9.5 H10",
  pin: "M8 14 L4.2 8.6 A4.5 4.5 0 1 1 11.8 8.6 Z M8 4.5 A1.6 1.6 0 1 0 8.01 4.5 Z",
  person: "M8 2.5 A2.5 2.5 0 1 1 7.99 2.5 Z M3.5 13.5 C3.5 9.5 12.5 9.5 12.5 13.5 Z",
  chest: "M2.5 6 H13.5 V13 H2.5 Z M2.5 6 C2.5 2.5 13.5 2.5 13.5 6 M2.5 8.5 H13.5 M7 7.5 H9 V10 H7 Z",
  anvil: "M2.5 4.5 H12 C12 7 10 8 9 8 V10.5 H11 V13 H4.5 V10.5 H6.5 V8 C4 8 2.5 6.5 2.5 4.5 Z",
  rock: "M3 12.5 L2.5 8 L5 4 L10 3 L13.5 7 L13 12.5 Z M5 4 L7.5 8 L13.5 7 M7.5 8 L6.5 12.5",
  star: "M8 2 L9.8 6 L14 6.3 L10.8 9.1 L11.8 13.5 L8 11.2 L4.2 13.5 L5.2 9.1 L2 6.3 L6.2 6 Z",
}).map(([name, path]) => [name, new Path2D(path)]));

const OUTLINED = new Set(["flag", "ring", "coin", "chest", "rock", "gem"]);
const CELL = 30;
const RADIUS = 11;
const LABEL_ZOOM = 0.45;

export function normalize(text) {
  return text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

/** A round badge with the category's icon, centred at (x, y) in CSS pixels. */
export function drawBadge(ctx, x, y, category, radius = RADIUS) {
  const style = STYLES[category] || STYLES.curiosity;
  ctx.save();
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fillStyle = style.color;
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = "rgba(10, 8, 6, 0.85)";
  ctx.stroke();
  const scale = (radius * 1.25) / 16;
  ctx.translate(x - 8 * scale, y - 8 * scale);
  ctx.scale(scale, scale);
  const icon = ICONS[style.icon];
  ctx.fillStyle = ctx.strokeStyle = "#17120c";
  ctx.lineWidth = 1.6;
  ctx.lineJoin = ctx.lineCap = "round";
  if (OUTLINED.has(style.icon)) {
    ctx.fill(icon, "evenodd");
    ctx.stroke(icon);
  } else {
    ctx.fill(icon, "evenodd");
  }
  ctx.restore();
}

export class Markers {
  constructor() {
    this.all = [];
    this.visible = new Set();
    this.order = [];
    this.drawn = [];
    this.highlight = null;
  }

  /** Markers from the API: {c, n, x, y, place?}; positions are tile centres. */
  set(list, order) {
    this.order = order;
    this.all = list.map((m, index) => ({ ...m, id: index, wx: m.x + 0.5, wy: m.y + 0.5, key: normalize(m.n) }));
    this.drawn = [];
  }

  counts() {
    const counts = {};
    for (const m of this.all) counts[m.c] = (counts[m.c] || 0) + 1;
    return counts;
  }

  search(query, limit = 40) {
    const words = normalize(query).split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const rank = (m) => this.order.indexOf(m.c);
    return this.all
      .filter((m) => words.every((word) => m.key.includes(word)))
      .sort((a, b) => rank(a) - rank(b) || a.n.localeCompare(b.n))
      .slice(0, limit);
  }

  draw(ctx, view) {
    const buckets = new Map();
    const margin = 40;
    for (const m of this.all) {
      if (!this.visible.has(m.c)) continue;
      const s = view.toScreen(m.wx, m.wy);
      if (s.x < -margin || s.y < -margin || s.x > view.width + margin || s.y > view.height + margin) continue;
      const key = `${Math.floor(s.x / CELL)},${Math.floor(s.y / CELL)}`;
      let bucket = buckets.get(key);
      if (!bucket) buckets.set(key, bucket = []);
      bucket.push({ m, s });
    }

    this.drawn = [];
    const labels = [];
    for (const bucket of buckets.values()) {
      if (bucket.length === 1) {
        const { m, s } = bucket[0];
        drawBadge(ctx, s.x, s.y, m.c);
        this.drawn.push({ x: s.x, y: s.y, r: RADIUS, items: [m] });
        if (m.place && view.cam.zoom >= LABEL_ZOOM) labels.push({ text: m.n, x: s.x + RADIUS + 4, y: s.y });
        continue;
      }
      const x = bucket.reduce((sum, b) => sum + b.s.x, 0) / bucket.length;
      const y = bucket.reduce((sum, b) => sum + b.s.y, 0) / bucket.length;
      const lead = bucket.reduce((best, b) => (this.order.indexOf(b.m.c) < this.order.indexOf(best.m.c) ? b : best)).m;
      drawBadge(ctx, x, y, lead.c, RADIUS + 2);
      const count = String(bucket.length);
      ctx.font = "600 10px system-ui, sans-serif";
      const width = Math.max(14, ctx.measureText(count).width + 6);
      ctx.fillStyle = "#17120c";
      ctx.beginPath();
      ctx.roundRect(x + 5, y - RADIUS - 6, width, 13, 6.5);
      ctx.fill();
      ctx.fillStyle = "#f4f1ea";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(count, x + 5 + width / 2, y - RADIUS + 0.5);
      this.drawn.push({ x, y, r: RADIUS + 2, items: bucket.map((b) => b.m) });
    }

    ctx.font = "600 12px system-ui, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.lineJoin = "round";
    const placed = [];
    for (const label of labels) {
      // Skip a label that would run into one already drawn.
      const box = { x0: label.x, x1: label.x + ctx.measureText(label.text).width, y0: label.y - 8, y1: label.y + 8 };
      if (placed.some((b) => box.x0 < b.x1 && b.x0 < box.x1 && box.y0 < b.y1 && b.y0 < box.y1)) continue;
      placed.push(box);
      ctx.lineWidth = 3.5;
      ctx.strokeStyle = "rgba(10, 8, 6, 0.9)";
      ctx.strokeText(label.text, label.x, label.y);
      ctx.fillStyle = "#f6ecd8";
      ctx.fillText(label.text, label.x, label.y);
    }

    if (this.highlight) {
      const s = view.toScreen(this.highlight.wx, this.highlight.wy);
      const pulse = (performance.now() / 600) % 1;
      ctx.beginPath();
      ctx.arc(s.x, s.y, RADIUS + 4 + pulse * 14, 0, Math.PI * 2);
      ctx.strokeStyle = `rgba(242, 179, 61, ${1 - pulse})`;
      ctx.lineWidth = 3;
      ctx.stroke();
    }
  }

  /** The badge under a point (CSS pixels), topmost first. */
  hit(x, y) {
    for (let i = this.drawn.length - 1; i >= 0; i--) {
      const d = this.drawn[i];
      if (Math.hypot(d.x - x, d.y - y) <= d.r + 3) return d;
    }
    return null;
  }
}
