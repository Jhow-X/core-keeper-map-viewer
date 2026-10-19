"""Turns a world file into what the page shows: terrain images cut like the
game's map parts, and markers for the legend."""

from __future__ import annotations

import struct
import zlib

import numpy as np

from . import gamedata
from .saves import PART_SIZE
from .world import SUBMAP_SIZE, WorldData

SUBMAPS_PER_PART = PART_SIZE // SUBMAP_SIZE


def render_parts(world: WorldData) -> dict[tuple[int, int], np.ndarray]:
    """
    The generated terrain as map parts (256x256 RGBA, top row first), coloured
    the way the game's map is: per tile, the drawable layer with the highest
    surface priority (MapUpdateSystem / TileAccessor.GetTopFromSelection).
    """
    colors = gamedata.tile_colors()
    priority = np.full(256, -1, np.int16)
    for rank, tile_type in enumerate(gamedata.SURFACE_PRIORITY):
        priority[tile_type] = len(gamedata.SURFACE_PRIORITY) - rank
    none_color = np.array(colors.get((0, 0), (0, 0, 0, 0)), np.uint8)
    default_color = np.array(colors.get(gamedata.DEFAULT_TILE, (0, 0, 0, 255)), np.uint8)

    parts: dict[tuple[int, int], np.ndarray] = {}
    for (sx, sy), layers in world.submaps.items():
        best = np.full((SUBMAP_SIZE, SUBMAP_SIZE), priority[0], np.int16)
        drawn = np.zeros((SUBMAP_SIZE, SUBMAP_SIZE), bool)
        color = np.broadcast_to(none_color, (SUBMAP_SIZE, SUBMAP_SIZE, 4)).copy()
        for tileset, tile_type, mask in layers:
            layer_color = colors.get((tileset, tile_type))
            if layer_color is None or not 0 <= tile_type < len(priority):
                continue
            drawn |= mask
            wins = mask & (priority[tile_type] > best)
            best[wins] = priority[tile_type]
            color[wins] = layer_color
        color[~drawn] = default_color

        key = (sx // SUBMAPS_PER_PART, sy // SUBMAPS_PER_PART)
        part = parts.get(key)
        if part is None:
            part = parts[key] = np.zeros((PART_SIZE, PART_SIZE, 4), np.uint8)
        x = (sx % SUBMAPS_PER_PART) * SUBMAP_SIZE
        bottom = (sy % SUBMAPS_PER_PART) * SUBMAP_SIZE
        # Mask rows go up from y = 0; image rows go down.
        part[PART_SIZE - bottom - SUBMAP_SIZE: PART_SIZE - bottom, x: x + SUBMAP_SIZE] = color[::-1]
    return parts


def encode_png(rgba: np.ndarray) -> bytes:
    height, width = rgba.shape[:2]
    rows = np.zeros((height, width * 4 + 1), np.uint8)  # filter byte 0 per row
    rows[:, 1:] = rgba.reshape(height, width * 4)

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows.tobytes(), 6)) + chunk(b"IEND", b"")


def markers(world: WorldData) -> list[dict]:
    """Points of interest: named places, then objects worth a marker."""
    objects = gamedata.load()["objects"]
    found = []
    for scene, x, y in world.dungeons:
        category, label = gamedata.scene_marker(scene)
        found.append({"c": category, "n": label, "x": x, "y": y, "place": True})
    for object_id, _, _, x, y in world.objects:
        name = objects.get(str(object_id))
        category = gamedata.object_category(name) if name else None
        if category:
            found.append({"c": category, "n": gamedata.object_label(name, category), "x": x, "y": y})
    return found
