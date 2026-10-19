import { Viewport } from "./view.js";
import { PART, decodePart, forgetVariants, layerBounds, paintPart, pixelAt, sortedStamps, stampDate } from "./layers.js";
import { Markers, drawBadge } from "./markers.js";
import { initInventory, selectedCharacter, showInventory } from "./inventory.js";

const REFRESH_MS = 5000;
const HIGHLIGHT_MS = 3500;
const TIMELINE_STEPS = 1000;
const TILE_GRID_ZOOM = 12;
const MAX_EXPORT_SIDE = 16384;
const MAX_EXPORT_PIXELS = 200e6;

const $ = (id) => document.getElementById(id);
const canvas = $("map");
const prefs = loadPrefs();

const state = {
  saves: [],
  save: null,
  world: null,
  tables: { categories: [], tiles: [], biomes: [] },
  tileNames: new Map(),
  layers: [],
  markers: new Markers(),
  view: {
    mode: prefs.mode === "heat" ? "heat" : "color",
    cutoff: null,
    dimTerrain: prefs.dim ?? true,
    stamps: new Uint32Array(0),
    heatVersion: 0,
  },
  timeline: TIMELINE_STEPS,
  grid: prefs.grid ?? false,
  autoRefresh: prefs.autoRefresh ?? true,
  loadToken: 0,
  checking: false,
  framed: null,
  hoverTile: null,
  playing: false,
  highlightUntil: 0,
};

const viewport = new Viewport(canvas);
viewport.onDraw = draw;
viewport.onHover = hover;
viewport.onClick = click;
viewport.onCameraChange = rememberCamera;

init();

// ---- Startup and loading -------------------------------------------------

async function init() {
  wireUi();
  initInventory();
  try {
    state.tables = await fetchJson("/api/gamedata");
  } catch (error) {
    status(`Tabelas do jogo indisponíveis: ${error.message}`, true);
  }
  for (const [r, g, b, tileset, type] of state.tables.tiles) state.tileNames.set((r << 16) | (g << 8) | b, `${tileset} · ${type}`);
  const defaults = state.tables.categories.filter((c) => c.visible).map((c) => c.id);
  state.markers.visible = new Set(prefs.categories ?? defaults);
  renderBiomes();
  document.body.classList.toggle("mode-inventory", prefs.tool === "inventory");
  await loadSaves();
  setMode(prefs.tool === "inventory" ? "inventory" : "map");
  setInterval(checkUpdates, REFRESH_MS);
}

/** The two tools share the panel: the map, and the inventory editor. */
function setMode(mode) {
  const inventory = mode === "inventory";
  document.body.classList.toggle("mode-inventory", inventory);
  $("tab-map").setAttribute("aria-selected", String(!inventory));
  $("tab-inventory").setAttribute("aria-selected", String(inventory));
  prefs.tool = mode;
  savePrefs();
  showInventory(inventory, state.save, prefs.character);
  if (!inventory) viewport.resize();
}

async function loadSaves() {
  status("Procurando saves…");
  let saves = [];
  try {
    ({ saves } = await fetchJson("/api/saves"));
  } catch (error) {
    status(error.message, true);
    return;
  }
  state.saves = saves;
  const select = $("save-select");
  select.hidden = saves.length < 2;
  select.replaceChildren(...saves.map((save) => new Option(save.id, save.id)));
  state.save = saves.find((save) => save.id === prefs.save) || saves[0] || null;
  if (!state.save) {
    renderWorlds();
    showEmpty("Nenhuma pasta de saves do Core Keeper encontrada.");
    status("");
    return;
  }
  select.value = state.save.id;
  $("save-path").textContent = state.save.path;
  $("save-path").title = state.save.path;
  const worlds = state.save.worlds;
  const world = worlds.find((w) => w.key === (state.world?.key ?? prefs.world)) || worlds.find((w) => w.maps.length || w.terrain) || worlds[0];
  renderWorlds();
  if (world) await selectWorld(world.key);
  else showEmpty("Nenhum mundo nesta pasta.");
}

async function selectWorld(key) {
  const world = state.save?.worlds.find((w) => w.key === key);
  if (!world) return;
  state.world = world;
  prefs.save = state.save.id;
  prefs.world = key;
  savePrefs();
  renderWorlds();
  stopPlaying();

  const token = ++state.loadToken;
  const hidden = new Set(prefs.hidden?.[key] || []);
  const sources = [];
  if (world.terrain) sources.push({ id: "terrain", kind: "terrain", label: "Terreno", enabled: prefs.terrain ?? true });
  for (const map of world.maps) sources.push({ id: map.id, kind: map.kind, label: map.label, enabled: !hidden.has(map.id) });
  state.layers = sources.map((source) => ({ ...source, parts: [], byKey: new Map(), revealed: 0, mtime: null, loading: true, error: null }));
  state.markers.set([], categoryOrder());
  state.markers.highlight = null;
  state.timeline = TIMELINE_STEPS;
  $("timeline").value = TIMELINE_STEPS;
  $("search").value = "";
  $("search-results").replaceChildren();
  for (const id of ["layers-section", "search-section", "legend-section", "view-section", "timeline-section", "export-section"]) $(id).hidden = false;
  renderLayers();
  renderLegend();
  if (!sources.length) showEmpty("Esse mundo ainda não tem mapa salvo.");
  else hideEmpty();
  status("Carregando mapas…");

  await Promise.all(state.layers.map((layer) => loadLayer(layer, token)));
  if (token !== state.loadToken) return;
  layersChanged();
  if (state.framed !== key) {
    // A link with #x,y,zoom opens there the first time; otherwise frame the map.
    const linked = state.framed === null && cameraFromHash();
    state.framed = key;
    if (linked) viewport.centerOn(linked.x, linked.y, linked.zoom);
    else viewport.fit(layerBounds(drawOrder()) || layerBounds(state.layers));
  }
  status(summary());
}

async function loadLayer(layer, token) {
  layer.loading = true;
  renderLayers();
  try {
    const body = await fetchJson(layer.kind === "terrain"
      ? `/api/world?${query({ save: state.save.id, world: state.world.key })}`
      : `/api/map?${query({ save: state.save.id, source: layer.id })}`);
    if (token !== state.loadToken) return;
    const parts = await Promise.all((layer.kind === "terrain" ? body.terrain : body.parts).map(decodePart));
    if (token !== state.loadToken) return;
    layer.parts = parts;
    layer.byKey = new Map(parts.map((part) => [`${part.x},${part.y}`, part]));
    layer.revealed = parts.reduce((sum, part) => sum + part.revealed, 0);
    layer.mtime = body.mtime;
    layer.error = null;
    if (layer.kind === "terrain") {
      state.markers.set(body.markers || [], categoryOrder());
      renderLegend();
    }
  } catch (error) {
    layer.error = error.message;
  } finally {
    layer.loading = false;
    renderLayers();
  }
}

/** The game rewrites its files while you play; reload the ones that changed. */
async function checkUpdates() {
  if (!state.autoRefresh || !state.world || state.checking || document.body.classList.contains("mode-inventory") || state.layers.some((layer) => layer.loading)) return;
  state.checking = true;
  const token = state.loadToken;
  let changed = false;
  try {
    for (const layer of state.layers) {
      let mtime;
      try {
        ({ mtime } = await fetchJson(layer.kind === "terrain"
          ? `/api/world?${query({ save: state.save.id, world: state.world.key, images: 0 })}`
          : `/api/map?${query({ save: state.save.id, source: layer.id, images: 0 })}`));
      } catch {
        continue; // probably mid-write; next round
      }
      if (token !== state.loadToken) return;
      if (mtime !== layer.mtime) {
        await loadLayer(layer, token);
        changed = true;
      }
    }
    if (changed && token === state.loadToken) {
      layersChanged();
      status(`Atualizado às ${new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })} · ${summary()}`);
    }
  } finally {
    state.checking = false;
  }
}

/** After layers load or are switched: new timeline and heat scale. */
function layersChanged() {
  state.view.stamps = sortedStamps(state.layers.filter((layer) => layer.enabled && layer.kind !== "terrain"));
  state.view.heatVersion++;
  forgetVariants(state.layers);
  updateTimeline();
  renderHeatLegend();
  viewport.requestDraw();
}

// ---- Drawing --------------------------------------------------------------

function drawOrder() {
  const rank = { terrain: 0, server: 1, character: 2 };
  return state.layers.filter((layer) => layer.enabled).sort((a, b) => rank[a.kind] - rank[b.kind]);
}

function draw(ctx, view) {
  const dpr = view.dpr;
  const scale = view.cam.zoom * dpr;
  const width = view.canvas.width, height = view.canvas.height;
  const toX = (wx) => (wx - view.cam.x) * scale + width / 2;
  const toY = (wy) => (view.cam.y - wy) * scale + height / 2;

  ctx.fillStyle = "#070605";
  ctx.fillRect(0, 0, width, height);
  // Nearest neighbour when zooming in: every tile stays a sharp square.
  ctx.imageSmoothingEnabled = scale < 1;
  for (const layer of drawOrder()) {
    for (const part of layer.parts) {
      const x0 = Math.round(toX(part.x * PART)), x1 = Math.round(toX(part.x * PART + PART));
      const y0 = Math.round(toY(part.y * PART + PART)), y1 = Math.round(toY(part.y * PART));
      if (x1 < 0 || y1 < 0 || x0 > width || y0 > height) continue;
      paintPart(part, layer, state.view);
      ctx.drawImage(part.canvas, x0, y0, x1 - x0, y1 - y0);
    }
  }

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (view.cam.zoom >= TILE_GRID_ZOOM) drawTileGrid(ctx, view);
  if (state.grid) drawGrid(ctx, view);
  if (state.hoverTile && view.cam.zoom >= 4) {
    const s = view.toScreen(state.hoverTile[0], state.hoverTile[1] + 1);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.8)";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(s.x, s.y, view.cam.zoom, view.cam.zoom);
  }
  state.markers.draw(ctx, view);
  if (state.markers.highlight) {
    if (performance.now() < state.highlightUntil) view.requestDraw();
    else state.markers.highlight = null;
  }
}

function drawTileGrid(ctx, view) {
  const a = view.toWorld(0, 0), b = view.toWorld(view.width, view.height);
  ctx.beginPath();
  for (let x = Math.ceil(a.x); x <= b.x; x++) {
    const s = view.toScreen(x, 0).x;
    ctx.moveTo(s, 0);
    ctx.lineTo(s, view.height);
  }
  for (let y = Math.ceil(b.y); y <= a.y; y++) {
    const s = view.toScreen(0, y).y;
    ctx.moveTo(0, s);
    ctx.lineTo(view.width, s);
  }
  ctx.strokeStyle = "rgba(0, 0, 0, 0.18)";
  ctx.lineWidth = 1;
  ctx.stroke();
}

function drawGrid(ctx, view) {
  const spacing = [8, 16, 32, 64, 128, 256, 512, 1024, 2048, 4096].find((s) => s * view.cam.zoom >= 90) || 4096;
  const a = view.toWorld(0, 0), b = view.toWorld(view.width, view.height);
  ctx.beginPath();
  for (let x = Math.ceil(a.x / spacing) * spacing; x <= b.x; x += spacing) {
    const s = Math.round(view.toScreen(x, 0).x) + 0.5;
    ctx.moveTo(s, 0);
    ctx.lineTo(s, view.height);
  }
  for (let y = Math.ceil(b.y / spacing) * spacing; y <= a.y; y += spacing) {
    const s = Math.round(view.toScreen(0, y).y) + 0.5;
    ctx.moveTo(0, s);
    ctx.lineTo(view.width, s);
  }
  ctx.strokeStyle = "rgba(255, 255, 255, 0.12)";
  ctx.lineWidth = 1;
  ctx.stroke();

  ctx.font = "11px system-ui, sans-serif";
  ctx.fillStyle = "rgba(236, 227, 212, 0.75)";
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  for (let x = Math.ceil(a.x / spacing) * spacing; x <= b.x; x += spacing) ctx.fillText(String(x), view.toScreen(x, 0).x + 3, 4);
  ctx.textBaseline = "bottom";
  for (let y = Math.ceil(b.y / spacing) * spacing; y <= a.y; y += spacing) ctx.fillText(String(y), 4, view.toScreen(0, y).y - 2);

  const origin = view.toScreen(0.5, 0.5);
  ctx.strokeStyle = "rgba(242, 179, 61, 0.9)";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(origin.x - 8, origin.y);
  ctx.lineTo(origin.x + 8, origin.y);
  ctx.moveTo(origin.x, origin.y - 8);
  ctx.lineTo(origin.x, origin.y + 8);
  ctx.stroke();
}

// ---- Pointer --------------------------------------------------------------

function hover(sx, sy) {
  const tooltip = $("tooltip");
  if (sx === null) {
    state.hoverTile = null;
    tooltip.hidden = true;
    $("readout").hidden = true;
    canvas.style.cursor = "";
    viewport.requestDraw();
    return;
  }
  const world = viewport.toWorld(sx, sy);
  const tile = [Math.floor(world.x), Math.floor(world.y)];
  const moved = !state.hoverTile || tile[0] !== state.hoverTile[0] || tile[1] !== state.hoverTile[1];
  state.hoverTile = tile;
  if (moved) showReadout(tile[0], tile[1]);

  const hit = state.markers.hit(sx, sy);
  canvas.style.cursor = hit ? "pointer" : "";
  if (hit) {
    showTooltip(hit, sx, sy);
  } else {
    tooltip.hidden = true;
  }
  if (moved && viewport.cam.zoom >= 4) viewport.requestDraw();
}

function click(sx, sy) {
  const hit = state.markers.hit(sx, sy);
  if (!hit) return;
  if (hit.items.length > 1) {
    const xs = hit.items.map((m) => m.wx), ys = hit.items.map((m) => m.wy);
    const spread = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
    const zoom = spread > 0 ? Math.min(viewport.width, viewport.height) / (spread * 2.5) : viewport.cam.zoom * 4;
    viewport.centerOn((Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, Math.max(zoom, viewport.cam.zoom * 2));
  } else {
    highlight(hit.items[0]);
  }
}

function showTooltip(hit, sx, sy) {
  const tooltip = $("tooltip");
  const labels = Object.fromEntries(state.tables.categories.map((c) => [c.id, c.label]));
  const lines = [];
  if (hit.items.length === 1) {
    const m = hit.items[0];
    lines.push(element("strong", m.n), element("span", `${labels[m.c] || m.c} · X ${Math.floor(m.x)}, Y ${Math.floor(m.y)}`));
  } else {
    lines.push(element("strong", `${hit.items.length} marcadores aqui`));
    for (const m of hit.items.slice(0, 8)) lines.push(element("span", m.n));
    if (hit.items.length > 8) lines.push(element("span", `e mais ${hit.items.length - 8}…`));
    lines.push(element("em", "Clique para aproximar"));
  }
  tooltip.replaceChildren(...lines);
  tooltip.hidden = false;
  const box = tooltip.getBoundingClientRect();
  const x = sx + 16 + box.width > viewport.width ? sx - 16 - box.width : sx + 16;
  const y = Math.min(Math.max(8, sy - box.height / 2), viewport.height - box.height - 8);
  tooltip.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

function showReadout(tx, ty) {
  const readout = $("readout");
  const parts = [element("span", `X ${tx} · Y ${ty}`)];
  let found = null, explored = false;
  for (const layer of drawOrder().reverse()) {
    const pixel = pixelAt(layer, tx, ty, state.view);
    if (!pixel) continue;
    if (layer.kind !== "terrain") explored = true;
    if (!found) found = { pixel, layer };
  }
  if (found) {
    const { r, g, b, stamp } = found.pixel;
    const swatch = element("span", "");
    swatch.className = "swatch";
    swatch.style.background = `rgb(${r}, ${g}, ${b})`;
    parts.push(swatch, element("span", state.tileNames.get((r << 16) | (g << 8) | b) || "Desconhecido"));
    if (stamp) parts.push(element("span", `visto em ${formatDate(stampDate(stamp))}`, "muted"));
    else if (!explored) parts.push(element("span", "ainda não explorado", "muted"));
  }
  readout.replaceChildren(...parts);
  readout.hidden = false;
}

function highlight(marker) {
  state.markers.highlight = marker;
  state.highlightUntil = performance.now() + HIGHLIGHT_MS;
  viewport.requestDraw();
}

function focusMarker(marker) {
  if (!state.markers.visible.has(marker.c)) {
    state.markers.visible.add(marker.c);
    saveCategories();
    renderLegend();
  }
  viewport.centerOn(marker.wx, marker.wy, Math.max(viewport.cam.zoom, 3));
  highlight(marker);
  document.body.classList.remove("panel-open");
}

// ---- Panel ----------------------------------------------------------------

function wireUi() {
  $("save-select").addEventListener("change", (event) => {
    state.save = state.saves.find((save) => save.id === event.target.value);
    prefs.save = state.save?.id;
    state.world = null;
    savePrefs();
    loadSaves().then(() => showInventory(document.body.classList.contains("mode-inventory"), state.save, prefs.character));
  });
  $("rescan").addEventListener("click", () => loadSaves());
  $("tab-map").addEventListener("click", () => setMode("map"));
  $("tab-inventory").addEventListener("click", () => setMode("inventory"));
  window.addEventListener("pagehide", () => {
    prefs.character = selectedCharacter();
    savePrefs();
  });
  $("terrain-toggle").addEventListener("change", (event) => {
    const terrain = state.layers.find((layer) => layer.kind === "terrain");
    if (!terrain) return;
    terrain.enabled = event.target.checked;
    prefs.terrain = terrain.enabled;
    savePrefs();
    renderLayers();
    viewport.requestDraw();
  });
  $("dim-toggle").addEventListener("change", (event) => {
    state.view.dimTerrain = event.target.checked;
    prefs.dim = state.view.dimTerrain;
    savePrefs();
    viewport.requestDraw();
  });
  for (const radio of document.querySelectorAll('input[name="mode"]')) {
    radio.checked = radio.value === state.view.mode;
    radio.addEventListener("change", () => {
      state.view.mode = radio.value;
      prefs.mode = radio.value;
      savePrefs();
      renderHeatLegend();
      viewport.requestDraw();
    });
  }
  $("grid").checked = state.grid;
  $("grid").addEventListener("change", (event) => {
    state.grid = prefs.grid = event.target.checked;
    savePrefs();
    viewport.requestDraw();
  });
  $("auto-refresh").checked = state.autoRefresh;
  $("auto-refresh").addEventListener("change", (event) => {
    state.autoRefresh = prefs.autoRefresh = event.target.checked;
    savePrefs();
  });
  $("timeline").addEventListener("input", (event) => {
    stopPlaying();
    state.timeline = Number(event.target.value);
    updateTimeline();
    viewport.requestDraw();
  });
  $("play").addEventListener("click", () => (state.playing ? stopPlaying() : play()));
  $("search").addEventListener("input", renderSearch);
  $("search").addEventListener("keydown", (event) => {
    if (event.key === "Enter") $("search-results").querySelector("button")?.click();
  });
  $("legend-all").addEventListener("click", () => {
    const all = state.tables.categories.map((c) => c.id);
    const everything = all.every((id) => state.markers.visible.has(id));
    state.markers.visible = new Set(everything ? [] : all);
    saveCategories();
    renderLegend();
    viewport.requestDraw();
  });
  $("export").addEventListener("click", exportPng);
  $("zoom-in").addEventListener("click", () => viewport.zoomBy(1.6));
  $("zoom-out").addEventListener("click", () => viewport.zoomBy(1 / 1.6));
  $("fit").addEventListener("click", () => viewport.fit(layerBounds(drawOrder())));
  $("open-panel").addEventListener("click", () => document.body.classList.add("panel-open"));
  $("close-panel").addEventListener("click", () => document.body.classList.remove("panel-open"));
  window.addEventListener("keydown", (event) => {
    if (event.target instanceof HTMLInputElement || event.ctrlKey || event.metaKey || document.body.classList.contains("mode-inventory")) return;
    if (event.key === "0") viewport.fit(layerBounds(drawOrder()));
    if (event.key === "/") {
      event.preventDefault();
      $("search").focus();
    }
  });
}

function renderWorlds() {
  const list = $("worlds");
  list.replaceChildren();
  for (const world of state.save?.worlds || []) {
    const button = document.createElement("button");
    button.type = "button";
    const hasMap = world.maps.length || world.terrain;
    if (!hasMap) button.classList.add("no-map");
    if (state.world?.key === world.key) button.setAttribute("aria-current", "true");
    const meta = world.local
      ? [world.mode, world.created && `criado em ${formatDay(world.created)}`, world.bossesKilled ? `${world.bossesKilled} chefes derrotados` : ""]
      : ["Servidor online (só o mapa explorado)"];
    if (!hasMap) meta.push("sem mapa");
    button.append(element("span", world.name, "name"), element("span", meta.filter(Boolean).join(" · "), "meta"));
    button.addEventListener("click", () => {
      selectWorld(world.key);
      document.body.classList.remove("panel-open");
    });
    const item = document.createElement("li");
    item.append(button);
    list.append(item);
  }
}

function renderLayers() {
  const terrain = state.layers.find((layer) => layer.kind === "terrain");
  $("terrain-controls").hidden = !terrain;
  if (terrain) {
    $("terrain-toggle").checked = terrain.enabled;
    $("dim-toggle").checked = state.view.dimTerrain;
    $("dim-toggle").disabled = !terrain.enabled;
    $("terrain-meta").textContent = terrain.loading
      ? "Lendo o arquivo do mundo…"
      : terrain.error
        ? `Erro: ${terrain.error}`
        : `Todo o terreno que o jogo já gerou (${formatInt(terrain.revealed)} blocos). O resto do mundo só existe depois que alguém chega perto.`;
    $("terrain-meta").classList.toggle("error", Boolean(terrain.error));
  }

  const list = $("layers");
  list.replaceChildren();
  const explored = state.layers.filter((layer) => layer.kind !== "terrain");
  if (!explored.length) list.append(element("li", "Nenhum mapa explorado salvo.", "muted small"));
  for (const layer of explored) {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = layer.enabled;
    input.addEventListener("change", () => {
      layer.enabled = input.checked;
      const hidden = new Set(prefs.hidden?.[state.world.key] || []);
      if (layer.enabled) hidden.delete(layer.id);
      else hidden.add(layer.id);
      prefs.hidden = { ...prefs.hidden, [state.world.key]: [...hidden] };
      savePrefs();
      layersChanged();
    });
    const label = document.createElement("label");
    const text = element("span", "");
    const meta = layer.loading ? "carregando…" : layer.error ? `erro: ${layer.error}` : `${formatInt(layer.revealed)} blocos · salvo ${formatAgo(layer.mtime)}`;
    text.append(
      element("span", layer.kind === "server" ? layer.label : `Mapa de ${layer.label}`, "name"),
      element("span", meta, layer.error ? "meta error" : "meta"),
    );
    label.append(input, text);
    const item = document.createElement("li");
    item.append(label);
    list.append(item);
  }
}

function renderLegend() {
  const counts = state.markers.counts();
  const list = $("legend");
  list.replaceChildren();
  for (const category of state.tables.categories) {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = state.markers.visible.has(category.id);
    input.addEventListener("change", () => {
      if (input.checked) state.markers.visible.add(category.id);
      else state.markers.visible.delete(category.id);
      saveCategories();
      viewport.requestDraw();
    });
    const icon = document.createElement("canvas");
    icon.width = icon.height = 20 * (window.devicePixelRatio || 1);
    icon.className = "badge";
    const ctx = icon.getContext("2d");
    ctx.scale(window.devicePixelRatio || 1, window.devicePixelRatio || 1);
    drawBadge(ctx, 10, 10, category.id, 8.5);
    const label = document.createElement("label");
    label.append(input, icon, element("span", category.label, "name"), element("span", formatInt(counts[category.id] || 0), "count"));
    if (!counts[category.id]) label.classList.add("empty-category");
    const item = document.createElement("li");
    item.append(label);
    list.append(item);
  }
  const all = state.tables.categories.every((c) => state.markers.visible.has(c.id));
  $("legend-all").textContent = all ? "Ocultar tudo" : "Mostrar tudo";
}

function renderBiomes() {
  $("biomes").replaceChildren(...state.tables.biomes.map((biome) => {
    const swatch = element("span", "");
    swatch.className = "swatch";
    swatch.style.background = `rgb(${biome.color.join(",")})`;
    const item = document.createElement("li");
    item.append(swatch, element("span", biome.label));
    return item;
  }));
}

function renderSearch() {
  const results = state.markers.search($("search").value);
  const list = $("search-results");
  list.replaceChildren();
  const labels = Object.fromEntries(state.tables.categories.map((c) => [c.id, c.label]));
  if ($("search").value.trim() && !results.length) list.append(element("li", "Nada encontrado.", "muted small"));
  for (const marker of results) {
    const button = document.createElement("button");
    button.type = "button";
    const icon = document.createElement("canvas");
    icon.width = icon.height = 18 * (window.devicePixelRatio || 1);
    icon.className = "badge";
    const ctx = icon.getContext("2d");
    ctx.scale(window.devicePixelRatio || 1, window.devicePixelRatio || 1);
    drawBadge(ctx, 9, 9, marker.c, 7.5);
    const text = element("span", "");
    text.append(element("span", marker.n, "name"), element("span", `${labels[marker.c] || ""} · X ${Math.floor(marker.x)}, Y ${Math.floor(marker.y)}`, "meta"));
    button.append(icon, text);
    button.addEventListener("click", () => focusMarker(marker));
    const item = document.createElement("li");
    item.append(button);
    list.append(item);
  }
}

function renderHeatLegend() {
  const stamps = state.view.stamps;
  $("heat-legend").hidden = state.view.mode !== "heat" || !stamps.length;
  if (stamps.length) {
    $("heat-old").textContent = formatDate(stampDate(stamps[0]));
    $("heat-new").textContent = formatDate(stampDate(stamps[stamps.length - 1]));
  }
}

// ---- Timeline -------------------------------------------------------------

function updateTimeline() {
  const stamps = state.view.stamps;
  const step = state.timeline;
  state.view.cutoff = step >= TIMELINE_STEPS || !stamps.length ? null : stamps[Math.floor((step / TIMELINE_STEPS) * (stamps.length - 1))];
  $("timeline").disabled = !stamps.length;
  $("play").disabled = !stamps.length;
  $("timeline-date").textContent = !stamps.length
    ? "Os mapas explorados não têm datas."
    : state.view.cutoff === null
      ? `Mostrando tudo, até ${formatDate(stampDate(stamps[stamps.length - 1]))}. Arraste para ver como o mapa foi revelado.`
      : `Até ${formatDate(stampDate(state.view.cutoff))}`;
}

function play() {
  if (!state.view.stamps.length) return;
  state.playing = true;
  $("play").textContent = "❚❚ Pausar";
  if (state.timeline >= TIMELINE_STEPS) state.timeline = 0;
  const tick = () => {
    if (!state.playing) return;
    state.timeline = Math.min(TIMELINE_STEPS, state.timeline + 3);
    $("timeline").value = state.timeline;
    updateTimeline();
    viewport.requestDraw();
    if (state.timeline >= TIMELINE_STEPS) stopPlaying();
    else requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

function stopPlaying() {
  state.playing = false;
  $("play").textContent = "▶ Reproduzir";
}

// ---- Export ---------------------------------------------------------------

function exportPng() {
  const layers = drawOrder();
  const bounds = layerBounds(layers);
  if (!bounds) return;
  const width = bounds.x1 - bounds.x0, height = bounds.y1 - bounds.y0;
  let scale = Number($("export-scale").value);
  while (scale > 1 && (width * scale > MAX_EXPORT_SIDE || height * scale > MAX_EXPORT_SIDE || width * height * scale * scale > MAX_EXPORT_PIXELS)) scale /= 2;
  const out = document.createElement("canvas");
  out.width = width * scale;
  out.height = height * scale;
  const ctx = out.getContext("2d");
  ctx.fillStyle = "#070605";
  ctx.fillRect(0, 0, out.width, out.height);
  ctx.imageSmoothingEnabled = false;
  for (const layer of layers) {
    for (const part of layer.parts) {
      paintPart(part, layer, state.view);
      ctx.drawImage(part.canvas, (part.x * PART - bounds.x0) * scale, (bounds.y1 - part.y * PART - PART) * scale, PART * scale, PART * scale);
    }
  }
  if ($("export-markers").checked) {
    const highlighted = state.markers.highlight;
    state.markers.highlight = null;
    state.markers.draw(ctx, {
      width: out.width,
      height: out.height,
      cam: { zoom: scale },
      toScreen: (wx, wy) => ({ x: (wx - bounds.x0) * scale, y: (bounds.y1 - wy) * scale }),
    });
    state.markers.highlight = highlighted;
    viewport.requestDraw();
  }
  out.toBlob((blob) => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `${slug(state.world.name)}-${new Date().toISOString().slice(0, 10)}.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    status(`Imagem exportada: ${out.width}×${out.height} px.`);
  }, "image/png");
}

// ---- Helpers --------------------------------------------------------------

let hashTimer = 0;

/** Keeps the camera in the address (#x,y,zoom) so a reload or a bookmark lands at the same spot. */
function rememberCamera() {
  clearTimeout(hashTimer);
  hashTimer = setTimeout(() => {
    const { x, y, zoom } = viewport.cam;
    history.replaceState(null, "", `#${Math.round(x)},${Math.round(y)},${Number(zoom.toPrecision(3))}`);
  }, 250);
}

function cameraFromHash() {
  const [x, y, zoom] = location.hash.slice(1).split(",").map(Number);
  return [x, y, zoom].every(Number.isFinite) && zoom > 0 ? { x, y, zoom } : null;
}

function categoryOrder() {
  return state.tables.categories.map((c) => c.id);
}

function summary() {
  const explored = state.layers.filter((layer) => layer.kind !== "terrain" && layer.enabled);
  const errors = state.layers.filter((layer) => layer.error).length;
  const bits = [`${explored.length} ${explored.length === 1 ? "mapa explorado" : "mapas explorados"}`];
  if (state.layers.some((layer) => layer.kind === "terrain")) bits.push(`${formatInt(state.markers.all.length)} marcadores`);
  if (errors) bits.push(`${errors} com erro`);
  return bits.join(" · ");
}

function showEmpty(text) {
  $("empty").textContent = text;
  $("empty").hidden = false;
}

function hideEmpty() {
  $("empty").hidden = true;
}

function status(text, error = false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", error);
}

function saveCategories() {
  prefs.categories = [...state.markers.visible];
  savePrefs();
  const all = state.tables.categories.every((c) => state.markers.visible.has(c.id));
  $("legend-all").textContent = all ? "Ocultar tudo" : "Mostrar tudo";
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function fetchJson(url) {
  const response = await fetch(url);
  let body = null;
  try {
    body = await response.json();
  } catch {
    // not JSON
  }
  if (!response.ok) throw new Error(body?.error || `HTTP ${response.status}`);
  return body;
}

function query(params) {
  return new URLSearchParams(params).toString();
}

function formatInt(value) {
  return Number(value || 0).toLocaleString("pt-BR");
}

function formatDate(date) {
  return date.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" });
}

function formatDay(iso) {
  const [year, month, day] = iso.split("-");
  return `${day}/${month}/${year}`;
}

function formatAgo(mtime) {
  if (!mtime) return "";
  const minutes = Math.round((Date.now() / 1000 - mtime) / 60);
  if (minutes < 1) return "agora";
  if (minutes < 60) return `há ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `há ${hours} h`;
  return `em ${formatDate(new Date(mtime * 1000))}`;
}

function slug(text) {
  return text.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^a-zA-Z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "mapa";
}

function loadPrefs() {
  try {
    return JSON.parse(localStorage.getItem("ckmapviewer") || "{}");
  } catch {
    return {};
  }
}

function savePrefs() {
  try {
    localStorage.setItem("ckmapviewer", JSON.stringify(prefs));
  } catch {
    // private window or storage off: preferences just don't stick
  }
}
