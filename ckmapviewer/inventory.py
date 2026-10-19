"""
A character's inventory: which slot is what, reading it from the character
save (saves/<n>.json) and writing edits back.

The save is the JSON Unity's JsonUtility writes for CharacterData. The
inventory is four parallel lists, one entry per slot: ``inventory`` (object
id, amount, variation), ``inventoryObjectNames`` (the object's name, which
the game uses to find modded items again), ``inventoryAuxData`` (extra data
of an item, e.g. a pet's name and talents) and ``lockedObjects``.

Writing only replaces those lists in the file's text: the rest of the file
keeps the game's exact bytes (JsonUtility prints some floats with digits
Python wouldn't, and a full rewrite would change them for nothing).
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import gamedata

MAX_STACK = 9999  # InventoryUtility.inventoryMaxAmountPerSlot
MAX_AMOUNT = 2**31 - 1

GAME_PROCESSES = {"CoreKeeper", "CoreKeeper.exe"}

EDITED_KEYS = ("inventory", "inventoryObjectNames", "inventoryAuxData")


class InventoryError(Exception):
    """A save that can't be edited, or an edit that would break it."""


class ConflictError(InventoryError):
    """The file changed on disk since the page read it."""


@dataclass(frozen=True)
class Slot:
    index: int
    group: str
    label: str
    accepts: tuple[str, ...] = ()  # object types allowed here; empty = anything
    editable: bool = True


def player_layout() -> list[Slot]:
    """
    The player's 130 slots, in the order InventoryConverter adds them to the
    player prefab: the inventory, the crafting output, the first equipment
    preset and the bag, the sell slots, the trash can, the vanity slots, the
    other two presets, pet, lantern, upgrade slot, then four pouches of 10.
    """
    slots: list[Slot] = []

    def add(group: str, label: str, accepts: tuple[str, ...] = (), editable: bool = True) -> None:
        slots.append(Slot(len(slots), group, label, accepts, editable))

    for i in range(50):
        add("hotbar" if i < 10 else "inventory", f"Barra rápida {i + 1}" if i < 10 else f"Inventário {i - 9}")
    add("internal", "Saída de criação", editable=False)

    def preset(number: int) -> None:
        group = f"preset{number}"
        add(group, "Capacete", ("Helm",))
        add(group, "Colar", ("Necklace",))
        add(group, "Peitoral", ("BreastArmor",))
        add(group, "Calças", ("PantsArmor",))
        add(group, "Anel", ("Ring",))
        add(group, "Anel", ("Ring",))
        add(group, "Mão secundária", ("Offhand",))

    preset(1)
    add("gear", "Bolsa", ("Bag",))
    for i in range(6):
        add("internal", f"Venda {i + 1}", editable=False)
    add("trash", "Lixeira")
    add("vanity", "Capacete (visual)", ("Helm",))
    add("vanity", "Peitoral (visual)", ("BreastArmor",))
    add("vanity", "Calças (visual)", ("PantsArmor",))
    preset(2)
    preset(3)
    add("gear", "Pet", ("Pet",))
    add("gear", "Lanterna", ("Lantern",))
    add("internal", "Melhoria", editable=False)
    for pouch in range(1, 5):
        add(f"pouch{pouch}", f"Algibeira {pouch}", ("Pouch",))
        for i in range(10):
            add(f"pouch{pouch}", f"Algibeira {pouch}, espaço {i + 1}")
    return slots


LAYOUT = player_layout()

# The PresetVanity mod appends the vanity helm, chest and pants of sets 2 and 3.
_VANITY = [slot for slot in LAYOUT if slot.group == "vanity"]
PRESET_VANITY = [
    Slot(len(LAYOUT) + len(_VANITY) * set_index + i, f"vanity{set_index + 2}", slot.label, slot.accepts)
    for set_index in range(2)
    for i, slot in enumerate(_VANITY)
]


def layout_for(size: int) -> list[Slot]:
    """The layout of a save with `size` slots; slots past the known ones are plain."""
    known = LAYOUT + PRESET_VANITY if size >= len(LAYOUT) + len(PRESET_VANITY) else LAYOUT
    return known[:size] + [Slot(i, "other", f"Espaço {i + 1}") for i in range(len(known), size)]


def game_running() -> bool:
    """Whether Core Keeper is open: it keeps the character in memory and would overwrite an edit."""
    try:
        if sys.platform.startswith("linux"):
            for pid in os.listdir("/proc"):
                if pid.isdigit():
                    try:
                        if Path("/proc", pid, "comm").read_text().strip() in GAME_PROCESSES:
                            return True
                    except OSError:
                        continue
            return False
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CoreKeeper.exe", "/NH"], capture_output=True, text=True, timeout=10).stdout
            return "CoreKeeper.exe" in out
        out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True, text=True, timeout=10).stdout
        return any(Path(line.strip()).name in GAME_PROCESSES for line in out.splitlines())
    except (OSError, subprocess.SubprocessError):
        return False


def signature(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_mtime_ns}-{stat.st_size}"


# ---- Reading -----------------------------------------------------------------

def _skip_space(text: str, at: int) -> int:
    while at < len(text) and text[at] in " \t\r\n":
        at += 1
    return at


def top_level_spans(text: str) -> dict[str, tuple[int, int]]:
    """Where each top-level value of a JSON object sits in the text: key -> (start, end)."""
    decoder = json.JSONDecoder()
    spans: dict[str, tuple[int, int]] = {}
    at = _skip_space(text, 0)
    if text[at:at + 1] != "{":
        raise InventoryError("o save não é um objeto JSON")
    at = _skip_space(text, at + 1)
    while text[at:at + 1] != "}":
        key, at = decoder.raw_decode(text, at)
        at = _skip_space(text, at)
        if text[at] != ":":
            raise InventoryError(f"JSON inesperado na posição {at}")
        start = _skip_space(text, at + 1)
        _, end = decoder.raw_decode(text, start)
        spans[key] = (start, end)
        at = _skip_space(text, end)
        if text[at] == ",":
            at = _skip_space(text, at + 1)
    return spans


def element_spans(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Where each element of the JSON array text[start:end] sits."""
    decoder = json.JSONDecoder()
    spans = []
    at = _skip_space(text, start + 1)
    while at < end - 1:
        _, element_end = decoder.raw_decode(text, at)
        spans.append((at, element_end))
        at = _skip_space(text, element_end)
        if text[at] == ",":
            at = _skip_space(text, at + 1)
    return spans


def _load(path: Path) -> tuple[str, dict]:
    # Bytes, not read_text: newline translation would change the file on Windows.
    try:
        text = path.read_bytes().decode("utf-8")
        data = json.loads(text.removeprefix("\ufeff"))
    except (OSError, ValueError) as error:
        raise InventoryError(f"não deu para ler {path.name}: {error}") from error
    lists = [data.get(key) for key in EDITED_KEYS]
    if not all(isinstance(value, list) for value in lists) or len({len(value) for value in lists}) != 1:
        raise InventoryError(f"{path.name} não tem o inventário no formato esperado")
    return text, data


def _session_active(data: dict) -> bool:
    value = (data.get("lastActiveSession") or {}).get("Value") or {}
    return any(value.get(part) for part in ("x", "y", "z", "w"))


def read_inventory(path: Path) -> dict:
    text, data = _load(path)
    items = gamedata.items()
    locked = data.get("lockedObjects") or []
    slots = []
    for index, (entry, name, aux) in enumerate(zip(*(data[key] for key in EDITED_KEYS))):
        object_id = int(entry.get("objectID", 0))
        slots.append({
            "id": object_id,
            "amount": int(entry.get("amount", 0)),
            "variation": int(entry.get("variation", 0)),
            "name": name or "",
            "aux": bool((aux or {}).get("data")),
            "locked": bool(locked[index]) if index < len(locked) else False,
            "known": object_id == 0 or object_id in items,
        })
    return {
        "signature": signature(path),
        "slots": slots,
        "layout": [
            {"group": slot.group, "label": slot.label, "accepts": [gamedata.object_type_id(name) for name in slot.accepts], "editable": slot.editable}
            for slot in layout_for(len(slots))
        ],
        "lastActiveSession": _session_active(data),
    }


# ---- Writing -----------------------------------------------------------------

def _dumps(value) -> str:
    """Compact JSON the way JsonUtility writes the inventory (ints and strings only)."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _check_amount(object_id: int, amount, index: int) -> int:
    if not isinstance(amount, int) or isinstance(amount, bool):
        raise InventoryError(f"quantidade inválida no espaço {index + 1}")
    item = gamedata.items().get(object_id)
    limit = MAX_STACK if item and item["stackable"] else MAX_AMOUNT
    if not 1 <= amount <= limit:
        raise InventoryError(f"quantidade fora do limite no espaço {index + 1} (1 a {limit})")
    return amount


def plan_edit(data: dict, wanted: list[dict]) -> tuple[list[tuple[str, int | None, object]], ...]:
    """
    Checks the slots the page sends and works out the new lists. Each wanted
    slot is {"src": original slot or None, "id", "amount", "variation"}; an
    item keeps its name and extra data when it comes from a slot holding the
    same object (moved or just recounted). Returns, per edited list, entries
    ("copy", original index, None) or ("new", None, value).
    """
    old = list(zip(*(data[key] for key in EDITED_KEYS)))
    if not isinstance(wanted, list) or len(wanted) != len(old):
        raise InventoryError(f"esperava {len(old)} espaços")
    layout = layout_for(len(old))
    items = gamedata.items()
    inventory, names, aux = [], [], []
    for index, slot in enumerate(wanted):
        if not isinstance(slot, dict):
            raise InventoryError(f"espaço {index + 1} inválido")
        object_id, src = slot.get("id"), slot.get("src")
        if not isinstance(object_id, int) or object_id < 0 or (src is not None and (not isinstance(src, int) or not 0 <= src < len(old))):
            raise InventoryError(f"espaço {index + 1} inválido")
        source = old[src] if src is not None else None
        same_object = source is not None and int(source[0].get("objectID", 0)) == object_id
        place = layout[index]

        if not place.editable:
            if src != index or not same_object or slot.get("amount") != source[0].get("amount") or slot.get("variation") != source[0].get("variation"):
                raise InventoryError(f"o espaço “{place.label}” não pode ser editado")
            for target, key in ((inventory, 0), (names, 1), (aux, 2)):
                target.append(("copy", index, None))
            continue

        if object_id == 0:
            empty = {"objectID": 0, "amount": 0, "variation": 0, "variationUpdateCount": 0}
            inventory.append(("new", None, empty))
            names.append(("new", None, ""))
            aux.append(("new", None, {"index": 0, "data": ""}))
            continue

        item = items.get(object_id)
        if item is None and not same_object:
            raise InventoryError(f"objeto {object_id} desconhecido no espaço {index + 1}")
        if place.accepts and (item is None or item["typeName"] not in place.accepts):
            raise InventoryError(f"{gamedata.item_label(object_id)} não vai no espaço “{place.label}”")
        amount = _check_amount(object_id, slot.get("amount"), index)
        variation = slot.get("variation", 0)
        if not isinstance(variation, int) or not -2**31 <= variation < 2**32:
            raise InventoryError(f"variação inválida no espaço {index + 1}")

        if same_object:
            entry = dict(source[0])
            if entry.get("amount") == amount and entry.get("variation") == variation:
                inventory.append(("copy", src, None))
            else:
                entry.update(amount=amount, variation=variation)
                inventory.append(("new", None, entry))
            names.append(("copy", src, None))
            aux.append(("copy", src, None))
        else:
            inventory.append(("new", None, {"objectID": object_id, "amount": amount, "variation": variation, "variationUpdateCount": 0}))
            names.append(("new", None, gamedata.object_name(object_id)))
            aux.append(("new", None, {"index": 0, "data": ""}))
    return inventory, names, aux


def apply_edit(text: str, data: dict, wanted: list[dict]) -> str:
    """The save text with the new inventory, every other byte as it was."""
    plans = plan_edit(data, wanted)
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    text = text[len(bom):]
    spans = top_level_spans(text)
    replacements = []
    for key, plan in zip(EDITED_KEYS, plans):
        start, end = spans[key]
        elements = element_spans(text, start, end)
        pieces = [text[slice(*elements[src])] if kind == "copy" else _dumps(value) for kind, src, value in plan]
        replacements.append((start, end, "[" + ",".join(pieces) + "]"))
    if _session_active(data):
        # The game only loads the inventory from the save when the world's copy of
        # the player isn't from the last session (StartGameRPCSystem); clearing it
        # is what a clean exit does (PlayerController's ClearLastActiveSession).
        start, end = spans["lastActiveSession"]
        replacements.append((start, end, '{"Value":{"x":0,"y":0,"z":0,"w":0}}'))
    for start, end, value in sorted(replacements, reverse=True):
        text = text[:start] + value + text[end:]

    # The result must parse and differ only where intended.
    result = json.loads(text)
    for key in data:
        if key not in EDITED_KEYS and key != "lastActiveSession" and result.get(key) != data[key]:
            raise InventoryError(f"a edição mudaria {key}; nada foi gravado")
    return bom + text


def backup_root() -> Path:
    if os.environ.get("CKMAP_BACKUP_DIR"):
        return Path(os.environ["CKMAP_BACKUP_DIR"])
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "core-keeper-map-viewer" / "backups"


def write_inventory(path: Path, save_id: str, expected_signature: str, wanted: list[dict]) -> dict:
    """Checks, backs up and writes. Returns {"signature", "backup"}."""
    if game_running():
        raise InventoryError("o Core Keeper está aberto. Feche o jogo antes de salvar: ele guarda o personagem na memória e gravaria por cima")
    if signature(path) != expected_signature:
        raise ConflictError("o arquivo do personagem mudou desde que a página o leu. Recarregue o inventário")
    text, data = _load(path)
    new_text = apply_edit(text, data, wanted)

    folder = backup_root() / re.sub(r"[^\w.-]+", "_", save_id)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = folder / f"{path.name}.{stamp}"
    shutil.copy2(path, backup)

    temporary = path.with_name(f".{path.name}.ckmapviewer")
    temporary.write_bytes(new_text.encode("utf-8"))
    os.replace(temporary, path)
    return {"signature": signature(path), "backup": str(backup)}
