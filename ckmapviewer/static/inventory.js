// Inventory editor: a character's slots laid out like the game's inventory,
// an item picker, and saving back into the character save (the server checks
// everything again, backs the file up and refuses while the game is open).

import { normalize } from "./markers.js";

const POLL_MS = 5000;
const SLOT_ICON = 32;
const EDITOR_ICON = 48;
const LIST_ICON = 24;
const MAX_STACK = 9999;
const MAX_RESULTS = 150;

const RARITY_COLORS = { "-1": "#a19a90", 0: "#efe6d4", 1: "#72d36b", 2: "#5aa9ff", 3: "#c582ff", 4: "#ffa13a" };

const $ = (id) => document.getElementById(id);

const inv = {
  save: null,
  char: null,
  data: null, // the last /api/inventory answer: what the file holds
  slots: [], // the edited slots: {src, id, amount, variation}
  selected: null,
  preset: 1,
  catalog: null,
  active: false,
  busy: false,
  banners: new Map(),
  pending: null, // character to switch to once unsaved changes are dealt with
  polling: false,
};

// ---- Public -----------------------------------------------------------------

export function initInventory() {
  $("inv-save").addEventListener("click", save);
  $("inv-revert").addEventListener("click", () => {
    resetSlots();
    clearBanner("result");
    render();
  });
  $("inv-reload").addEventListener("click", () => load(inv.char, { keepSelection: true }));
  $("item-search").addEventListener("input", renderCatalog);
  $("item-search").addEventListener("keydown", (event) => {
    if (event.key === "Enter") $("catalog").querySelector("button")?.click();
  });
  $("open-panel-inv").addEventListener("click", () => document.body.classList.add("panel-open"));
  window.addEventListener("keydown", (event) => {
    if (!inv.active || event.target instanceof HTMLInputElement || event.ctrlKey || event.metaKey) return;
    if ((event.key === "Delete" || event.key === "Backspace") && inv.selected !== null) {
      event.preventDefault();
      setSlot(inv.selected, empty());
    }
  });
  window.addEventListener("beforeunload", (event) => {
    if (dirtyCount()) event.preventDefault();
  });
  setInterval(poll, POLL_MS);
}

/** Shows or hides the editor; the save folder comes from the map side. */
export async function showInventory(active, save, preferred) {
  inv.active = active;
  if (!active) return;
  if (save?.id !== inv.save?.id) {
    inv.save = save;
    inv.char = null;
    inv.data = null;
  }
  inv.save = save;
  if (!inv.catalog) await loadCatalog();
  renderCharacters();
  const characters = save?.characters || [];
  if (inv.char === null && characters.length) {
    const first = characters.find((c) => c.number === preferred) || characters[0];
    await load(first.number);
  } else {
    render();
  }
}

export function selectedCharacter() {
  return inv.char;
}

// ---- Loading ----------------------------------------------------------------

async function loadCatalog() {
  try {
    const body = await fetchJson("/api/items");
    const byId = new Map();
    const list = body.items.map(([id, name, en, type, stackable, initial, rarity, x, y, w, h]) => {
      const item = { id, name, en, type, stackable: Boolean(stackable), initial, rarity, x, y, w, h, key: normalize(`${name} ${en}`) };
      byId.set(id, item);
      return item;
    });
    inv.catalog = { byId, list, atlas: body.atlas, icons: Boolean(body.icons), types: body.types, rarities: body.rarities };
    // The version keeps the browser from pairing a cached atlas with new positions.
    document.documentElement.style.setProperty("--item-icons", `url("/data/items.png?v=${body.icons}")`);
  } catch (error) {
    inv.catalog = { byId: new Map(), list: [], atlas: [1, 1], icons: false, types: {}, rarities: {} };
    setBanner("catalog", "error", `Lista de itens indisponível: ${error.message}`);
  }
}

async function load(number, { keepSelection = false } = {}) {
  if (number === null || number === undefined || !inv.save) return;
  if (number !== inv.char && dirtyCount()) {
    inv.pending = number;
    setBanner("switch", "warning", `Há ${plural(dirtyCount(), "alteração não salva", "alterações não salvas")} em ${inv.data?.name}.`, [
      ["Descartar e trocar", () => { clearBanner("switch"); const target = inv.pending; inv.pending = null; resetSlots(); load(target); }],
      ["Continuar editando", () => { clearBanner("switch"); inv.pending = null; }],
    ]);
    return;
  }
  inv.busy = true;
  try {
    const data = await fetchJson(`/api/inventory?${new URLSearchParams({ save: inv.save.id, char: number })}`);
    const changedCharacter = number !== inv.char;
    inv.char = number;
    inv.data = data;
    resetSlots();
    if (changedCharacter || !keepSelection) inv.selected = null;
    clearBanner("conflict");
    clearBanner("load");
    if (changedCharacter) clearBanner("result");
  } catch (error) {
    setBanner("load", "error", `Não deu para ler o personagem: ${error.message}`);
  } finally {
    inv.busy = false;
  }
  renderCharacters();
  render();
}

/** Follows the game: reloads when the file changes, warns when it's open. */
async function poll() {
  if (!inv.active || !inv.data || inv.busy || inv.polling) return;
  inv.polling = true;
  try {
    const data = await fetchJson(`/api/inventory?${new URLSearchParams({ save: inv.save.id, char: inv.char })}`);
    if (data.signature !== inv.data.signature) {
      if (dirtyCount()) {
        setBanner("conflict", "warning", "O jogo gravou este personagem de novo depois que você começou a editar. Salvar agora seria recusado.", [
          ["Recarregar (descarta suas alterações)", () => load(inv.char, { keepSelection: true })],
        ]);
      } else {
        inv.data = data;
        resetSlots();
        render();
      }
    } else if (data.gameRunning !== inv.data.gameRunning) {
      inv.data.gameRunning = data.gameRunning;
      render();
    }
  } catch {
    // the game may be writing the file; next round
  } finally {
    inv.polling = false;
  }
}

async function save() {
  if (!dirtyCount() || inv.busy) return;
  inv.busy = true;
  render();
  try {
    const response = await fetch(`/api/inventory?${new URLSearchParams({ save: inv.save.id, char: inv.char })}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CKMap": "1" },
      body: JSON.stringify({ signature: inv.data.signature, slots: inv.slots }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || `HTTP ${response.status}`);
    inv.busy = false;
    await load(inv.char, { keepSelection: true });
    setBanner("result", "success", `Salvo. O arquivo anterior foi copiado para ${body.backup}`);
  } catch (error) {
    setBanner("result", "error", error.message);
  } finally {
    inv.busy = false;
    render();
  }
}

// ---- Editing ----------------------------------------------------------------

function empty() {
  return { src: null, id: 0, amount: 0, variation: 0 };
}

function resetSlots() {
  inv.slots = (inv.data?.slots || []).map((slot, index) => ({ src: index, id: slot.id, amount: slot.amount, variation: slot.variation }));
}

function changed(index) {
  const slot = inv.slots[index];
  const original = inv.data.slots[index];
  if (!slot.id && !original.id) return false;
  return slot.src !== index || slot.id !== original.id || slot.amount !== original.amount || slot.variation !== original.variation;
}

function dirtyCount() {
  if (!inv.data) return 0;
  let count = 0;
  for (let i = 0; i < inv.slots.length; i++) if (changed(i)) count++;
  return count;
}

function itemOf(slot) {
  return slot.id ? inv.catalog.byId.get(slot.id) || null : null;
}

/** What a slot shows: catalogue item, or the name the save stored for an unknown object. */
function describe(slot) {
  if (!slot.id) return null;
  const item = itemOf(slot);
  const original = slot.src !== null ? inv.data.slots[slot.src] : null;
  const sameObject = original && original.id === slot.id;
  return {
    item,
    name: item ? item.name : spelledOut(sameObject ? original.name : "") || `Objeto ${slot.id}`,
    aux: Boolean(sameObject && original.aux),
  };
}

function accepts(index, slot) {
  const place = inv.data.layout[index];
  if (!place.editable) return false;
  if (!slot.id || !place.accepts.length) return true;
  const item = itemOf(slot);
  return Boolean(item && place.accepts.includes(item.type));
}

function setSlot(index, slot) {
  if (!inv.data.layout[index].editable) return;
  if (!accepts(index, slot)) {
    flash(`${describe(slot)?.name} não vai no espaço “${inv.data.layout[index].label}”.`);
    return;
  }
  inv.slots[index] = slot;
  clearBanner("result");
  render();
}

function amountLimits(slot) {
  const item = itemOf(slot);
  if (!item) return { min: 1, max: 2 ** 31 - 1, kind: "value" };
  if (item.stackable) return { min: 1, max: MAX_STACK, kind: "stack" };
  if (item.initial > 1) return { min: 1, max: 2 ** 31 - 1, kind: "durability", full: item.initial };
  return { min: 1, max: 2 ** 31 - 1, kind: "value" };
}

function setAmount(index, value) {
  const slot = inv.slots[index];
  const { min, max } = amountLimits(slot);
  const amount = Math.min(max, Math.max(min, Math.round(Number(value) || min)));
  inv.slots[index] = { ...slot, amount };
  clearBanner("result");
  render({ keepEditor: true });
}

/** Drag and drop: swaps, merges equal stacks, or copies with Ctrl/Alt. */
function move(from, to, copy) {
  if (from === to) return;
  const a = inv.slots[from], b = inv.slots[to];
  if (!inv.data.layout[to].editable || (!copy && !inv.data.layout[from].editable)) return;
  const item = itemOf(a);
  if (copy) {
    if (!accepts(to, a)) return flash(`${describe(a).name} não vai no espaço “${inv.data.layout[to].label}”.`);
    inv.slots[to] = { ...a };
  } else if (b.id === a.id && b.variation === a.variation && item?.stackable) {
    const total = a.amount + b.amount;
    inv.slots[to] = { ...b, amount: Math.min(MAX_STACK, total) };
    inv.slots[from] = total > MAX_STACK ? { ...a, amount: total - MAX_STACK } : empty();
  } else {
    if (!accepts(to, a)) return flash(`${describe(a).name} não vai no espaço “${inv.data.layout[to].label}”.`);
    if (!accepts(from, b)) return flash(`${describe(b).name} não vai no espaço “${inv.data.layout[from].label}”.`);
    inv.slots[to] = a;
    inv.slots[from] = b;
  }
  inv.selected = to;
  clearBanner("result");
  render();
}

/** Puts a catalogue item in the selected slot, or in the first free one. */
function placeItem(item) {
  let index = inv.selected;
  const fits = (i) => inv.data.layout[i].editable && (!inv.data.layout[i].accepts.length || inv.data.layout[i].accepts.includes(item.type));
  if (index === null || !fits(index)) {
    index = [...inv.slots.keys()].find((i) => i < 50 && !inv.slots[i].id);
    if (index === undefined) return flash("O inventário está cheio. Selecione um espaço para trocar o item.");
  }
  const current = inv.slots[index];
  const amount = current.id === item.id ? current.amount : item.stackable ? 1 : Math.max(1, item.initial);
  inv.selected = index;
  setSlot(index, { src: current.id === item.id ? current.src : null, id: item.id, amount, variation: current.id === item.id ? current.variation : 0 });
  const input = $("slot-amount");
  if (input) {
    input.focus();
    input.select();
  }
}

// ---- Rendering --------------------------------------------------------------

function render({ keepEditor = false } = {}) {
  renderBar();
  renderBanners();
  renderSlots();
  if (!keepEditor) renderEditor();
  else updateEditorMeta();
  renderCatalog();
}

function renderCharacters() {
  const list = $("characters");
  list.replaceChildren();
  const characters = inv.save?.characters || [];
  if (!characters.length) list.append(element("li", "Nenhum personagem nesta pasta.", "muted small"));
  for (const character of characters) {
    const button = document.createElement("button");
    button.type = "button";
    if (character.number === inv.char) button.setAttribute("aria-current", "true");
    button.append(element("span", character.name, "name"), element("span", `saves/${character.number}.json`, "meta"));
    button.addEventListener("click", () => {
      load(character.number);
      document.body.classList.remove("panel-open");
    });
    const item = document.createElement("li");
    item.append(button);
    list.append(item);
  }
}

function renderBar() {
  const count = inv.data ? dirtyCount() : 0;
  $("inv-name").textContent = inv.data ? `Inventário de ${inv.data.name}` : "Inventário";
  $("inv-status").textContent = !inv.data
    ? ""
    : count
      ? `${plural(count, "espaço alterado", "espaços alterados")}, ainda não salvo${count === 1 ? "" : "s"}`
      : `saves/${inv.char}.json · sem alterações`;
  $("inv-save").disabled = !count || inv.busy || Boolean(inv.data?.gameRunning);
  $("inv-save").textContent = inv.busy ? "Salvando…" : "Salvar no jogo";
  $("inv-revert").disabled = !count || inv.busy;
}

function setBanner(key, kind, text, actions = []) {
  inv.banners.set(key, { kind, text, actions });
  renderBanners();
}

function clearBanner(key) {
  if (inv.banners.delete(key)) renderBanners();
}

let flashTimer = 0;
function flash(text) {
  setBanner("flash", "error", text);
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => clearBanner("flash"), 4000);
}

function renderBanners() {
  const holder = $("inv-banners");
  holder.replaceChildren();
  const all = [...inv.banners.values()];
  if (inv.data?.gameRunning) {
    all.unshift({ kind: "warning", text: "O Core Keeper está aberto. Feche o jogo para salvar: enquanto está aberto, ele guarda o personagem na memória e gravaria por cima da edição.", actions: [] });
  }
  if (inv.data?.lastActiveSession && dirtyCount()) {
    all.push({ kind: "info", text: "Ao voltar a um mundo, o jogo usa o inventário que ficou guardado no mundo. Ao salvar, o editor marca a última partida como encerrada, para o jogo carregar o inventário editado.", actions: [] });
  }
  for (const banner of all) {
    const box = element("div", "", `banner ${banner.kind}`);
    box.append(element("span", banner.text));
    for (const [label, action] of banner.actions) {
      const button = element("button", label, "small-button");
      button.type = "button";
      button.addEventListener("click", action);
      box.append(button);
    }
    holder.append(box);
  }
}

function renderSlots() {
  const body = $("inv-body");
  body.replaceChildren();
  if (!inv.data) {
    body.append(element("p", inv.save?.characters?.length ? "Escolha um personagem." : "Nenhum personagem encontrado.", "muted empty-note"));
    return;
  }
  const layout = inv.data.layout;
  const groups = {};
  layout.forEach((place, index) => (groups[place.group] ||= []).push(index));

  // Equipment: preset tabs, the preset's slots, then bag, pet, lantern, vanity, trash.
  const gear = section("Equipamento");
  const tabs = element("div", "", "preset-tabs");
  for (const number of [1, 2, 3]) {
    if (!groups[`preset${number}`]) continue;
    const used = groups[`preset${number}`].filter((i) => inv.slots[i].id).length;
    const tab = element("button", `Conjunto ${number}${used ? ` · ${used}` : ""}`, "small-button");
    tab.type = "button";
    tab.setAttribute("aria-pressed", String(inv.preset === number));
    tab.addEventListener("click", () => {
      inv.preset = number;
      render({ keepEditor: true });
    });
    tabs.append(tab);
  }
  gear.append(tabs);
  const equipment = element("div", "", "equipment");
  equipment.append(row((groups[`preset${inv.preset}`] || []).map((i) => cell(i))));
  // With the PresetVanity mod each set has its own vanity slots.
  const vanity = (inv.preset > 1 && groups[`vanity${inv.preset}`]) || groups.vanity || [];
  equipment.append(row([...(groups.gear || []), ...vanity, ...(groups.trash || [])].map((i) => cell(i))));
  gear.append(equipment);
  body.append(gear);

  const bag = section("Inventário", "A primeira linha é a barra rápida. Arraste para mover; Ctrl ao soltar copia.");
  bag.append(grid([...(groups.hotbar || [])], "hotbar"), grid([...(groups.inventory || [])]));
  body.append(bag);

  const pouchGroups = [1, 2, 3, 4].map((n) => groups[`pouch${n}`]).filter(Boolean);
  if (pouchGroups.length) {
    const pouches = section("Algibeiras", "O primeiro espaço é a algibeira; os outros 10, o que vai dentro dela.");
    for (const indices of pouchGroups) {
      const line = element("div", "", "pouch-row");
      line.append(cell(indices[0]), grid(indices.slice(1)));
      pouches.append(line);
    }
    body.append(pouches);
  }

  const others = [...(groups.internal || []), ...(groups.other || [])].filter((i) => inv.slots[i].id || changed(i));
  if (others.length) {
    const rest = section("Espaços internos", "Usados pelo jogo durante a partida; só leitura.");
    rest.append(row(others.map((i) => cell(i))));
    body.append(rest);
  }
}

function section(title, note) {
  const box = element("section", "", "inv-section");
  box.append(element("h3", title));
  if (note) box.append(element("p", note, "muted small"));
  return box;
}

function row(children) {
  const box = element("div", "", "slot-row");
  box.append(...children);
  return box;
}

function grid(indices, extra = "") {
  const box = element("div", "", `slot-grid ${extra}`);
  box.append(...indices.map((i) => slotButton(i)));
  return box;
}

function cell(index) {
  const box = element("div", "", "slot-cell");
  box.append(slotButton(index), element("span", inv.data.layout[index].label, "caption"));
  return box;
}

function slotButton(index) {
  const place = inv.data.layout[index];
  const slot = inv.slots[index];
  const info = describe(slot);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "slot";
  button.dataset.index = index;
  if (index === inv.selected) button.classList.add("selected");
  if (!place.editable) button.classList.add("readonly");
  if (changed(index)) button.classList.add("changed");
  if (place.accepts.length && !info) button.classList.add("hint");
  if (inv.data.slots[index].locked) button.append(element("span", "", "lock"));
  button.setAttribute("aria-label", `${place.label}: ${info ? `${info.name}, ${slot.amount}` : "vazio"}`);

  if (info) {
    if (info.item) button.style.setProperty("--rarity", RARITY_COLORS[info.item.rarity] || RARITY_COLORS[0]);
    button.append(icon(info.item, SLOT_ICON));
    const limits = amountLimits(slot);
    if (limits.kind === "stack" && slot.amount > 1) button.append(element("span", compact(slot.amount), "count"));
    if (limits.kind === "durability") {
      const bar = element("span", "", "durability");
      const fill = document.createElement("i");
      const ratio = Math.max(0, Math.min(1, slot.amount / limits.full));
      fill.style.width = `${ratio * 100}%`;
      fill.style.background = ratio > 0.5 ? "#72d36b" : ratio > 0.2 ? "#f2b33d" : "#e5534b";
      bar.append(fill);
      button.append(bar);
    }
    if (place.editable) {
      button.draggable = true;
      button.addEventListener("dragstart", (event) => {
        event.dataTransfer.setData("text/x-ckmap-slot", String(index));
        event.dataTransfer.effectAllowed = "copyMove";
        hideTooltip();
      });
    }
  }
  button.addEventListener("click", () => {
    inv.selected = index;
    render();
    if (window.matchMedia("(max-width: 760px)").matches) document.body.classList.add("panel-open");
  });
  button.addEventListener("dragover", (event) => {
    if (!place.editable || !event.dataTransfer.types.includes("text/x-ckmap-slot")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = event.ctrlKey || event.altKey ? "copy" : "move";
    button.classList.add("drop");
  });
  button.addEventListener("dragleave", () => button.classList.remove("drop"));
  button.addEventListener("drop", (event) => {
    event.preventDefault();
    button.classList.remove("drop");
    const from = Number(event.dataTransfer.getData("text/x-ckmap-slot"));
    if (Number.isInteger(from)) move(from, index, event.ctrlKey || event.altKey);
  });
  button.addEventListener("mouseenter", (event) => showTooltip(index, event));
  button.addEventListener("mousemove", (event) => moveTooltip(event));
  button.addEventListener("mouseleave", hideTooltip);
  return button;
}

function icon(item, box) {
  const holder = element("span", "", "item-icon");
  holder.style.width = holder.style.height = `${box}px`;
  if (!item || !inv.catalog.icons) {
    holder.classList.add("missing");
    holder.textContent = item ? item.name.slice(0, 2) : "?";
    return holder;
  }
  const [atlasWidth, atlasHeight] = inv.catalog.atlas;
  // Whole multiples keep pixel art sharp: most icons are at most 16 pixels.
  let scale = box / Math.max(item.w, item.h, 16);
  if (scale >= 1 && Math.max(item.w, item.h) <= 16) scale = Math.floor(scale);
  const sprite = document.createElement("i");
  sprite.style.width = `${item.w * scale}px`;
  sprite.style.height = `${item.h * scale}px`;
  sprite.style.backgroundSize = `${atlasWidth * scale}px ${atlasHeight * scale}px`;
  sprite.style.backgroundPosition = `${-item.x * scale}px ${-item.y * scale}px`;
  if (scale < 1) sprite.classList.add("smooth");
  holder.append(sprite);
  return holder;
}

function renderEditor() {
  const box = $("slot-editor");
  box.replaceChildren();
  if (!inv.data || inv.selected === null) {
    box.append(element("p", "Clique num espaço do inventário para editar. Delete esvazia o espaço selecionado.", "muted small"));
    return;
  }
  const index = inv.selected;
  const place = inv.data.layout[index];
  const slot = inv.slots[index];
  const info = describe(slot);
  box.append(element("p", place.label + (inv.data.slots[index].locked ? " · travado no jogo" : ""), "slot-label"));

  if (!place.editable) {
    box.append(element("p", "Espaço interno do jogo: só leitura.", "muted small"));
  }
  if (!info) {
    if (place.editable) box.append(element("p", place.accepts.length ? "Vazio. Escolha abaixo um item que caiba aqui." : "Vazio. Escolha um item na lista abaixo.", "muted small"));
    return;
  }

  const head = element("div", "", "editor-head");
  head.append(icon(info.item, EDITOR_ICON));
  const title = element("div", "");
  const name = element("strong", info.name, "item-name");
  if (info.item) name.style.color = RARITY_COLORS[info.item.rarity] || "";
  title.append(name, element("span", itemMeta(info.item, slot), "muted small block", "editor-meta"));
  head.append(title);
  box.append(head);
  if (!place.editable) return;

  const limits = amountLimits(slot);
  const label = { stack: "Quantidade", durability: "Durabilidade", value: "Valor" }[limits.kind];
  const field = element("label", "", "field");
  field.append(element("span", label));
  const input = document.createElement("input");
  input.type = "number";
  input.id = "slot-amount";
  input.min = limits.min;
  input.max = limits.max;
  input.value = slot.amount;
  input.addEventListener("change", () => setAmount(index, input.value));
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") setAmount(index, input.value);
  });
  field.append(input);
  box.append(field);

  const quick = element("div", "", "quick");
  const add = (text, value, title) => {
    const button = element("button", text, "small-button");
    button.type = "button";
    if (title) button.title = title;
    button.addEventListener("click", () => setAmount(index, value));
    quick.append(button);
  };
  if (limits.kind === "stack") {
    for (const value of [1, 10, 100, 999]) add(String(value), value);
    add("Máx.", MAX_STACK, "9.999, o máximo de uma pilha");
  } else if (limits.kind === "durability") {
    add("Reparar", limits.full, `Durabilidade cheia (${formatInt(limits.full)})`);
  }
  if (quick.children.length) box.append(quick);

  const advanced = document.createElement("details");
  advanced.className = "advanced";
  advanced.append(element("summary", "Avançado"));
  const variation = element("label", "", "field");
  variation.append(element("span", "Variação"));
  const variationInput = document.createElement("input");
  variationInput.type = "number";
  variationInput.value = slot.variation;
  variationInput.addEventListener("change", () => {
    inv.slots[index] = { ...inv.slots[index], variation: Math.round(Number(variationInput.value) || 0) };
    render({ keepEditor: true });
  });
  variation.append(variationInput);
  advanced.append(variation, element("p", "Usada por comidas cozidas (ingredientes), tintas e alguns objetos. Mude só se souber o valor.", "muted small"));
  box.append(advanced);

  if (info.aux) box.append(element("p", "Este item tem dados extras (por exemplo, nome e talentos de um pet). Eles vão junto quando você move o item; trocar o item os descarta.", "note small"));
  if (info.item?.type === petType() && !info.aux) box.append(element("p", "Pets novos entram sem nome e sem talentos.", "note small"));

  const actions = element("div", "", "quick");
  const clear = element("button", "Esvaziar espaço", "small-button danger");
  clear.type = "button";
  clear.addEventListener("click", () => setSlot(index, empty()));
  actions.append(clear);
  if (changed(index)) {
    const undo = element("button", "Desfazer este espaço", "small-button");
    undo.type = "button";
    undo.addEventListener("click", () => {
      const original = inv.data.slots[index];
      inv.slots[index] = { src: index, id: original.id, amount: original.amount, variation: original.variation };
      render();
    });
    actions.append(undo);
  }
  box.append(actions);
}

function updateEditorMeta() {
  const meta = $("editor-meta");
  if (meta && inv.selected !== null) meta.textContent = itemMeta(itemOf(inv.slots[inv.selected]), inv.slots[inv.selected]);
  const input = $("slot-amount");
  if (input && document.activeElement !== input && inv.selected !== null) input.value = inv.slots[inv.selected].amount;
}

function itemMeta(item, slot) {
  if (!item) return `Objeto ${slot.id} (não está na lista de itens do jogo)`;
  const bits = [inv.catalog.types[item.type] || "", inv.catalog.rarities[item.rarity] || ""];
  const limits = amountLimits(slot);
  if (limits.kind === "durability") bits.push(`durabilidade ${formatInt(slot.amount)}/${formatInt(limits.full)}`);
  else if (limits.kind === "stack") bits.push(`${formatInt(slot.amount)} na pilha`);
  return bits.filter(Boolean).join(" · ");
}

let petTypeId;
function petType() {
  if (petTypeId === undefined) petTypeId = Number(Object.entries(inv.catalog.types).find(([, label]) => label === "Pet")?.[0] ?? -1);
  return petTypeId;
}

function renderCatalog() {
  const list = $("catalog");
  const hint = $("catalog-hint");
  list.replaceChildren();
  if (!inv.catalog || !inv.data) {
    hint.textContent = "";
    return;
  }
  const place = inv.selected !== null ? inv.data.layout[inv.selected] : null;
  const restrict = place && place.editable && place.accepts.length ? place.accepts : null;
  const words = normalize($("item-search").value).split(/\s+/).filter(Boolean);
  $("catalog-title").textContent = inv.selected !== null && place?.editable ? `Colocar em “${place.label}”` : "Adicionar item";

  let results = inv.catalog.list;
  if (restrict) results = results.filter((item) => restrict.includes(item.type));
  if (words.length) results = results.filter((item) => words.every((word) => item.key.includes(word)));
  else if (!restrict) {
    const where = place?.editable ? `vai para “${place.label}”` : "vai para o primeiro espaço livre do inventário";
    hint.textContent = `Digite para buscar entre ${formatInt(inv.catalog.list.length)} itens. O item escolhido ${where}.`;
    return;
  }
  const first = words[0] || "";
  results = [...results].sort((a, b) =>
    (b.key.startsWith(first) - a.key.startsWith(first)) || (b.rarity - a.rarity) || a.name.localeCompare(b.name, "pt-BR"));
  hint.textContent = results.length
    ? `${formatInt(results.length)} ${results.length === 1 ? "item" : "itens"}${results.length > MAX_RESULTS ? `; mostrando ${MAX_RESULTS}` : ""}.`
    : "Nenhum item encontrado.";
  for (const item of results.slice(0, MAX_RESULTS)) {
    const button = document.createElement("button");
    button.type = "button";
    button.append(icon(item, LIST_ICON));
    const text = element("span", "");
    const name = element("span", item.name, "name");
    name.style.color = RARITY_COLORS[item.rarity] || "";
    text.append(name, element("span", [inv.catalog.types[item.type], item.en !== item.name ? item.en : ""].filter(Boolean).join(" · "), "meta"));
    button.append(text);
    button.addEventListener("click", () => placeItem(item));
    const entry = document.createElement("li");
    entry.append(button);
    list.append(entry);
  }
}

// ---- Tooltip -----------------------------------------------------------------

function showTooltip(index, event) {
  const slot = inv.slots[index];
  const info = describe(slot);
  const tooltip = $("inv-tooltip");
  const lines = [];
  if (info) {
    const name = element("strong", info.name);
    if (info.item) name.style.color = RARITY_COLORS[info.item.rarity] || "";
    lines.push(name, element("span", itemMeta(info.item, slot)));
  } else {
    lines.push(element("strong", "Vazio"));
  }
  lines.push(element("em", inv.data.layout[index].label));
  tooltip.replaceChildren(...lines);
  tooltip.hidden = false;
  moveTooltip(event);
}

function moveTooltip(event) {
  const tooltip = $("inv-tooltip");
  if (tooltip.hidden) return;
  const host = $("inventory-view").getBoundingClientRect();
  const box = tooltip.getBoundingClientRect();
  let x = event.clientX - host.left + 16, y = event.clientY - host.top + 16;
  if (x + box.width > host.width - 8) x = event.clientX - host.left - box.width - 12;
  if (y + box.height > host.height - 8) y = event.clientY - host.top - box.height - 12;
  tooltip.style.transform = `translate(${Math.round(x)}px, ${Math.round(y)}px)`;
}

function hideTooltip() {
  $("inv-tooltip").hidden = true;
}

// ---- Helpers -----------------------------------------------------------------

function element(tag, text, className, id) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  if (id) node.id = id;
  return node;
}

function spelledOut(name) {
  return (name || "").replace(/([a-z0-9])([A-Z])/g, "$1 $2").replace(/_/g, " ").trim();
}

function compact(value) {
  return value >= 10000 ? `${Math.floor(value / 1000)}k` : String(value);
}

function formatInt(value) {
  return Number(value || 0).toLocaleString("pt-BR");
}

function plural(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

async function fetchJson(url) {
  const response = await fetch(url);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(body?.error || `HTTP ${response.status}`);
  return body;
}
