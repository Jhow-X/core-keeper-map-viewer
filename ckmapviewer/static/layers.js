// Map layers: the parts (256x256 tiles) of an explored map or of the
// terrain, decoded once and repainted when the colour mode or the timeline
// changes.

import { decodePng } from "./png.js";

export const PART = 256;
const PIXELS = PART * PART;

const HEAT_STOPS = [
  [0, [48, 18, 86]],
  [0.25, [120, 28, 109]],
  [0.5, [196, 60, 78]],
  [0.75, [246, 132, 34]],
  [1, [252, 238, 140]],
];
const HEAT_UNKNOWN = [96, 96, 96];
const TERRAIN_DIM = 0.38;
const TERRAIN_GRAY = 0.3;

export const HEAT_LUT = (() => {
  const lut = new Uint8Array(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let k = 0;
    while (k < HEAT_STOPS.length - 2 && t > HEAT_STOPS[k + 1][0]) k++;
    const [t0, c0] = HEAT_STOPS[k];
    const [t1, c1] = HEAT_STOPS[k + 1];
    const f = (t - t0) / (t1 - t0);
    for (let c = 0; c < 3; c++) lut[i * 3 + c] = Math.round(c0[c] + (c1[c] - c0[c]) * f);
  }
  return lut;
})();

const scratch = new ImageData(PART, PART);
const scratch32 = new Uint32Array(scratch.data.buffer);

function base64Bytes(text) {
  const binary = atob(text);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/** A part from the API: {x, y, png, time?} with base64 PNGs. */
export async function decodePart(raw) {
  const image = await decodePng(base64Bytes(raw.png));
  if (image.width !== PART || image.height !== PART) throw new Error(`parte ${raw.x},${raw.y} com tamanho ${image.width}x${image.height}`);
  const color = image.data;
  let stamp = null;
  if (raw.time) {
    const time = (await decodePng(base64Bytes(raw.time))).data;
    stamp = new Uint32Array(PIXELS);
    for (let i = 0, j = 0; i < PIXELS; i++, j += 4) {
      // MapUI.CurrentMapTimestampColor: unix seconds / 4, big end first.
      stamp[i] = ((time[j] << 24) | (time[j + 1] << 16) | (time[j + 2] << 8) | time[j + 3]) >>> 0;
    }
  }

  let revealed = 0, minCol = PART, maxCol = -1, minRow = PART, maxRow = -1;
  let minStamp = Infinity, maxStamp = 0;
  for (let row = 0, i = 0; row < PART; row++) {
    for (let col = 0; col < PART; col++, i++) {
      if (!color[i * 4 + 3]) continue;
      revealed++;
      if (col < minCol) minCol = col;
      if (col > maxCol) maxCol = col;
      if (row < minRow) minRow = row;
      if (row > maxRow) maxRow = row;
      const s = stamp ? stamp[i] : 0;
      if (s) {
        if (s < minStamp) minStamp = s;
        if (s > maxStamp) maxStamp = s;
      }
    }
  }
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = PART;
  return {
    x: raw.x,
    y: raw.y,
    color,
    stamp,
    revealed,
    // In tiles: a pixel's column is x, its row counts down from the part's top.
    bbox: revealed ? {
      x0: raw.x * PART + minCol, x1: raw.x * PART + maxCol + 1,
      y0: raw.y * PART + PART - 1 - maxRow, y1: raw.y * PART + PART - minRow,
    } : null,
    minStamp: minStamp === Infinity ? 0 : minStamp,
    maxStamp,
    canvas,
    ctx: canvas.getContext("2d"),
    painted: null,
    variants: {},
  };
}

export function layerBounds(layers) {
  let bounds = null;
  for (const layer of layers) {
    for (const part of layer.parts) {
      const b = part.bbox;
      if (!b) continue;
      bounds = bounds ? {
        x0: Math.min(bounds.x0, b.x0), y0: Math.min(bounds.y0, b.y0),
        x1: Math.max(bounds.x1, b.x1), y1: Math.max(bounds.y1, b.y1),
      } : { ...b };
    }
  }
  return bounds;
}

/** Every visible pixel's timestamp across the layers, sorted: the scale of the timeline and of the heat colours. */
export function sortedStamps(layers) {
  let total = 0;
  for (const layer of layers) for (const part of layer.parts) if (part.stamp) total += part.revealed;
  const all = new Uint32Array(total);
  let n = 0;
  for (const layer of layers) {
    for (const part of layer.parts) {
      if (!part.stamp) continue;
      for (let i = 0; i < PIXELS; i++) {
        if (part.color[i * 4 + 3] && part.stamp[i]) all[n++] = part.stamp[i];
      }
    }
  }
  return all.subarray(0, n).sort();
}

function upperBound(sorted, value) {
  let lo = 0, hi = sorted.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (sorted[mid] <= value) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function variant(part, name, build) {
  if (!part.variants[name]) part.variants[name] = build();
  return part.variants[name];
}

function heatColors(part, view) {
  return variant(part, `heat${view.heatVersion}`, () => {
    const out = new Uint8Array(PIXELS * 4);
    const sorted = view.stamps;
    const cache = new Map();
    for (let i = 0, j = 0; i < PIXELS; i++, j += 4) {
      if (!part.color[j + 3]) continue;
      const s = part.stamp ? part.stamp[i] : 0;
      let rgb = HEAT_UNKNOWN;
      if (s && sorted.length) {
        let index = cache.get(s);
        if (index === undefined) {
          index = Math.min(255, Math.floor((upperBound(sorted, s) / sorted.length) * 255));
          cache.set(s, index);
        }
        rgb = [HEAT_LUT[index * 3], HEAT_LUT[index * 3 + 1], HEAT_LUT[index * 3 + 2]];
      }
      out[j] = rgb[0];
      out[j + 1] = rgb[1];
      out[j + 2] = rgb[2];
      out[j + 3] = 255;
    }
    return out;
  });
}

function scaled(part, name, shade) {
  return variant(part, name, () => {
    const out = new Uint8Array(part.color);
    for (let j = 0; j < out.length; j += 4) shade(out, j);
    return out;
  });
}

/**
 * Brings a part's canvas up to date. view: {mode: "color"|"heat",
 * cutoff: stamp or null, dimTerrain, stamps, heatVersion}. The timeline only
 * applies to explored maps; the terrain has no timestamps.
 */
export function paintPart(part, layer, view) {
  const terrain = layer.kind === "terrain";
  const cutoff = terrain ? null : view.cutoff;
  const whole = cutoff === null || part.maxStamp <= cutoff;
  const key = terrain ? `t:${view.mode}:${view.dimTerrain}` : `${view.mode}:${view.heatVersion}:${whole ? "all" : cutoff}`;
  if (part.painted === key) return;
  part.painted = key;

  let source = part.color;
  if (terrain && view.mode === "heat") {
    source = scaled(part, "gray", (px, j) => {
      const gray = (px[j] * 0.3 + px[j + 1] * 0.59 + px[j + 2] * 0.11) * TERRAIN_GRAY;
      px[j] = px[j + 1] = px[j + 2] = gray;
    });
  } else if (terrain && view.dimTerrain) {
    source = scaled(part, "dim", (px, j) => {
      px[j] *= TERRAIN_DIM;
      px[j + 1] *= TERRAIN_DIM;
      px[j + 2] *= TERRAIN_DIM;
    });
  } else if (!terrain && view.mode === "heat") {
    source = heatColors(part, view);
  }

  const source32 = new Uint32Array(source.buffer, source.byteOffset, PIXELS);
  if (whole) {
    scratch32.set(source32);
  } else {
    const stamp = part.stamp;
    for (let i = 0; i < PIXELS; i++) scratch32[i] = stamp[i] <= cutoff ? source32[i] : 0;
  }
  part.ctx.putImageData(scratch, 0, 0);
}

/** Drops cached colour variants (the heat scale changed). */
export function forgetVariants(layers) {
  for (const layer of layers) {
    for (const part of layer.parts) {
      part.variants = {};
      part.painted = null;
    }
  }
}

/** What a layer shows at a tile, or null: {r, g, b, stamp}. */
export function pixelAt(layer, tx, ty, view) {
  const px = Math.floor(tx / PART), py = Math.floor(ty / PART);
  const part = layer.byKey.get(`${px},${py}`);
  if (!part) return null;
  const col = tx - px * PART, row = PART - 1 - (ty - py * PART);
  const i = row * PART + col;
  const j = i * 4;
  if (!part.color[j + 3]) return null;
  const stamp = part.stamp ? part.stamp[i] : 0;
  if (layer.kind !== "terrain" && view.cutoff !== null && stamp > view.cutoff) return null;
  return { r: part.color[j], g: part.color[j + 1], b: part.color[j + 2], stamp };
}

/** Timestamps are unix seconds / 4. */
export function stampDate(stamp) {
  return new Date(stamp * 4 * 1000);
}
