"""Reads Core Keeper save folders: worlds, characters and their revealed maps.

Layout of a save folder (one per platform account, e.g. ``Steam/<id>``)::

    worldinfos/<slot>.worldinfo         world name, guid, seed, mode (JSON)
    saves/<character>.json              character, with the servers it joined
    maps/<character>/<server>.mapparts  what that character revealed on a
                                        server, <server> being the index in
                                        the character's ``servers`` list
    servermaps/<slot>.mapparts          the map a hosted world keeps for
                                        everyone (map sharing)
    worlds/<slot>.world                 the world itself (see world.py)

A ``.mapparts`` file is gzip-compressed JSON. The map is cut into parts of
256x256 tiles; each part is a PNG with one pixel per tile plus a second PNG
holding, per pixel, when it last changed. Files ending in ``.pugbackup`` are
the game's previous copy and are ignored.
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

PART_SIZE = 256

STEAM_APP_ID = "1621690"

MODE_NAMES = {0: "Normal", 1: "Difícil", 2: "Criativo", 4: "Casual"}


class MapFormatError(Exception):
    pass


@dataclass
class MapSource:
    """One map file: a character's map of a world, or a world's shared map."""

    id: str
    kind: str
    label: str
    path: Path

    def to_json(self) -> dict:
        stat = self.path.stat()
        return {"id": self.id, "kind": self.kind, "label": self.label, "mtime": stat.st_mtime, "size": stat.st_size}


@dataclass
class World:
    key: str
    name: str
    guid: str = ""
    slot: int | None = None
    seed: str = ""
    mode: str = ""
    created: str = ""
    bosses_killed: int = 0
    local: bool = True
    world_file: Path | None = None
    maps: list[MapSource] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "guid": self.guid,
            "slot": self.slot,
            "seed": self.seed,
            "mode": self.mode,
            "created": self.created,
            "bossesKilled": self.bosses_killed,
            "local": self.local,
            "terrain": self.world_file is not None and self.world_file.exists(),
            "maps": [source.to_json() for source in self.maps if source.path.exists()],
        }


@dataclass
class Character:
    """A character save, saves/<number>.json."""

    number: int
    name: str
    path: Path

    def to_json(self) -> dict:
        return {"number": self.number, "name": self.name, "mtime": self.path.stat().st_mtime if self.path.exists() else None}


@dataclass
class SaveDir:
    id: str
    path: Path
    worlds: list[World]
    characters: list[Character] = field(default_factory=list)

    def world(self, key: str) -> World | None:
        return next((world for world in self.worlds if world.key == key), None)

    def source(self, source_id: str) -> MapSource | None:
        for world in self.worlds:
            for source in world.maps:
                if source.id == source_id:
                    return source
        return None

    def character(self, number: int) -> Character | None:
        return next((character for character in self.characters if character.number == number), None)

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "path": str(self.path),
            "worlds": [world.to_json() for world in self.worlds],
            "characters": [character.to_json() for character in self.characters],
        }


def default_roots() -> list[Path]:
    """Where the game keeps its saves on each platform (the "Core Keeper" folder)."""
    home = Path.home()
    roots = [home / ".config/unity3d/Pugstorm/Core Keeper"]
    if sys.platform == "darwin":
        roots.append(home / "Library/Application Support/Pugstorm/Core Keeper")
    if os.name == "nt":
        profile = Path(os.environ.get("USERPROFILE", home))
        roots.append(profile / "AppData/LocalLow/Pugstorm/Core Keeper")
    # Windows build running under Proton.
    for steam in (home / ".steam/steam", home / ".local/share/Steam", home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"):
        roots.append(steam / f"steamapps/compatdata/{STEAM_APP_ID}/pfx/drive_c/users/steamuser/AppData/LocalLow/Pugstorm/Core Keeper")
    return [root for root in roots if root.is_dir()]


def is_save_dir(path: Path) -> bool:
    return any((path / name).is_dir() for name in ("worldinfos", "saves", "maps", "servermaps"))


def find_save_dirs(roots: list[Path]) -> list[tuple[str, Path]]:
    """Every save folder under the roots, as (id, path); a root may itself be one."""
    found: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    def add(path: Path, label: str) -> None:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            found.append((label, path))

    for root in roots:
        if is_save_dir(root):
            add(root, root.name)
            continue
        # <root>/<platform>/<account>, e.g. Steam/298690390.
        for depth in (1, 2, 3):
            for path in sorted(root.glob("/".join(["*"] * depth))):
                if path.is_dir() and is_save_dir(path) and not any(parent in seen for parent in path.resolve().parents):
                    add(path, str(path.relative_to(root)))
    return found


def read_json(path: Path) -> dict:
    data = path.read_bytes()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return json.loads(data.decode("utf-8-sig"))


def numbered_files(folder: Path, suffix: str) -> list[tuple[int, Path]]:
    """Files named <number><suffix>, by number; skips the game's .pugbackup copies."""
    files = []
    if folder.is_dir():
        for path in folder.iterdir():
            stem = path.name[: -len(suffix)] if path.name.endswith(suffix) else None
            if stem is not None and stem.isdigit() and path.is_file():
                files.append((int(stem), path))
    return sorted(files)


def fixed_string(value) -> str:
    """
    Decodes a Unity FixedString as the game serializes it: a length plus
    fields "byteNNNN" and "offsetNNNN" (16 more bytes, numbered from NNNN).
    """
    if not isinstance(value, dict):
        return ""
    length = value.get("utf8LengthInBytes", 0)
    raw = bytearray(max(0, length))

    def collect(node: dict, base: int) -> None:
        for key, item in node.items():
            digits = key.lstrip("abcdefghijklmnopqrstuvwxyz")
            if not digits.isdigit():
                continue
            index = base + int(digits)
            if key.startswith("offset") and isinstance(item, dict):
                collect(item, index)
            elif key.startswith("byte") and isinstance(item, int) and index < len(raw):
                raw[index] = item & 0xFF

    collect(value.get("bytes") or {}, 0)
    return bytes(raw).decode("utf-8", errors="replace")


def character_name(save: dict) -> str:
    for key in ("characterCustomizationNew", "characterCustomization"):
        name = fixed_string((save.get(key) or {}).get("name"))
        if name:
            return name
    return ""


def mode_name(mode: int) -> str:
    if mode in MODE_NAMES:
        return MODE_NAMES[mode]
    names = [name for flag, name in MODE_NAMES.items() if flag and mode & flag]
    return " + ".join(names) if names else str(mode)


def load_save_dir(save_id: str, path: Path) -> SaveDir:
    worlds: dict[str, World] = {}
    by_guid: dict[str, World] = {}

    for slot, info_path in numbered_files(path / "worldinfos", ".worldinfo"):
        try:
            info = read_json(info_path)
        except (OSError, ValueError):
            continue
        created = info.get("creationDate") or {}
        world = World(
            key=f"slot:{slot}",
            name=info.get("name") or f"Mundo {slot}",
            guid=info.get("guid", ""),
            slot=slot,
            seed=str(info.get("seedString") or info.get("seed") or ""),
            mode=mode_name(info.get("mode", 0)),
            created=f"{created['year']:04}-{created.get('month', 1):02}-{created.get('day', 1):02}" if created.get("year") else "",
            bosses_killed=info.get("bossesKilled", 0),
        )
        world_file = path / "worlds" / f"{slot}.world.gzip"
        world.world_file = world_file if world_file.is_file() else None
        worlds[world.key] = world
        if world.guid:
            by_guid[world.guid] = world

    for slot, map_path in numbered_files(path / "servermaps", ".mapparts.gzip"):
        world = worlds.get(f"slot:{slot}")
        if world is None:
            world = worlds[f"slot:{slot}"] = World(key=f"slot:{slot}", name=f"Mundo {slot}", slot=slot)
        world.maps.append(MapSource(f"server:{slot}", "server", "Mapa do mundo (compartilhado)", map_path))

    characters = {number: save_path for number, save_path in numbered_files(path / "saves", ".json")}
    character_list = []
    for number, save_path in characters.items():
        try:
            name = character_name(read_json(save_path))
        except (OSError, ValueError):
            name = ""
        character_list.append(Character(number, name or f"Personagem {number}", save_path))
    maps_dir = path / "maps"
    for folder in sorted(maps_dir.iterdir() if maps_dir.is_dir() else [], key=lambda p: (len(p.name), p.name)):
        if not folder.name.isdigit():
            continue
        character = int(folder.name)
        name, servers = "", []
        if character in characters:
            try:
                save = read_json(characters[character])
                name = character_name(save)
                servers = save.get("servers") or []
            except (OSError, ValueError):
                pass
        who = name or f"Personagem {character}"
        for server, map_path in numbered_files(folder, ".mapparts.gzip"):
            guid = servers[server].get("serverGuid", "") if server < len(servers) else ""
            world = by_guid.get(guid) if guid else None
            if world is None:
                key = f"guid:{guid}" if guid else "unknown"
                world = worlds.get(key)
                if world is None:
                    title = f"Servidor {guid[:8]}" if guid else "Mapas sem mundo"
                    world = worlds[key] = World(key=key, name=title, guid=guid, local=False)
                    if guid:
                        by_guid[guid] = world
            label = who if character in characters else f"{who} (personagem apagado)"
            world.maps.append(MapSource(f"char:{character}:{server}", "character", label, map_path))

    ordered = sorted(worlds.values(), key=lambda w: (not w.local, w.slot if w.slot is not None else 0, w.name))
    return SaveDir(save_id, path, ordered, character_list)


def load_map(path: Path) -> list[dict]:
    """The parts of a map file: [{"x", "y", "png", "time"}], images as PNG bytes."""
    data = path.read_bytes()
    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError) as error:
            raise MapFormatError(f"arquivo incompleto ou corrompido: {error}") from error
    elif not data.lstrip()[:1] == b"{":
        raise MapFormatError("formato desconhecido (não é gzip nem JSON)")
    try:
        parts = json.loads(data)["mapParts"]
        keys, values = parts["keys"], parts["values"]
    except (ValueError, KeyError, TypeError) as error:
        raise MapFormatError(f"JSON inesperado: {error}") from error
    result = []
    for key, value in zip(keys, values):
        result.append({
            "x": int(key["x"]),
            "y": int(key["y"]),
            "png": bytes(value.get("png") or b""),
            "time": bytes(value.get("timestampPng") or b""),
        })
    return result


class MapCache:
    """Parsed map files, re-read when the game rewrites them."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[Path, tuple[tuple[int, int], list[dict]]] = {}

    def get(self, path: Path) -> tuple[float, list[dict]]:
        stat = path.stat()
        signature = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            cached = self._entries.get(path)
            if cached and cached[0] == signature:
                return stat.st_mtime, cached[1]
        parts = load_map(path)
        with self._lock:
            self._entries[path] = (signature, parts)
        return stat.st_mtime, parts
