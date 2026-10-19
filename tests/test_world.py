import os
import struct
import unittest
import zlib
from pathlib import Path

import numpy as np

from ckmapviewer import gamedata, terrain
from ckmapviewer.world import TYPES, WorldData, _layout, _size_in_chunk, read_world

TRANSLATION = 5560902727204706568
SUBMAP = 13163596565325215301
SUBMAP_LAYERS = 8960563578729339433

WALL, GROUND = 35, 46
TILESET = 2


def decode_png(data: bytes) -> np.ndarray:
    """Just enough PNG for what encode_png writes: 8-bit RGBA, filter 0."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    at, idat, size = 8, b"", None
    while at < len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        payload = data[at + 8:at + 8 + length]
        assert zlib.crc32(kind + payload) == struct.unpack(">I", data[at + 8 + length:at + 12 + length])[0]
        if kind == b"IHDR":
            size = struct.unpack(">II", payload[:8])
            assert payload[8:10] == b"\x08\x06"
        elif kind == b"IDAT":
            idat += payload
        at += 12 + length
    width, height = size
    rows = np.frombuffer(zlib.decompress(idat), np.uint8).reshape(height, 1 + width * 4)
    assert not rows[:, 0].any()
    return rows[:, 1:].reshape(height, width, 4)


class LayoutTest(unittest.TestCase):
    def test_submap_archetype(self):
        # Entity, then components by their memory order, then the buffer; 128 entities per chunk.
        types = [SUBMAP_LAYERS, SUBMAP, TRANSLATION]
        sizes = {t: _size_in_chunk(TYPES[t][1], TYPES[t][2], TYPES[t][4]) for t in types}
        kinds = {t: TYPES[t][1] for t in types}
        layout = _layout(types, sizes, kinds)
        self.assertEqual(layout.capacity, 128)
        self.assertEqual([layout.offsets[t] for t in (0, TRANSLATION, SUBMAP, SUBMAP_LAYERS)], [0, 1024, 2560, 3584])
        self.assertEqual(layout.buffers, [SUBMAP_LAYERS])


class TerrainTest(unittest.TestCase):
    def setUp(self):
        self.colors = gamedata.tile_colors()

    def color(self, tile_type):
        return tuple(self.colors[(TILESET, tile_type)])

    def test_priority_and_placement(self):
        ground = np.ones((64, 64), bool)
        wall = np.zeros((64, 64), bool)
        wall[3, 5] = True  # y = 3, x = 5
        world = WorldData(submaps={
            (0, 0): [(TILESET, GROUND, ground), (TILESET, WALL, wall)],
            (5, 6): [(TILESET, WALL, ground)],
        })
        parts = terrain.render_parts(world)
        self.assertEqual(sorted(parts), [(0, 0), (1, 1)])

        part = parts[(0, 0)]
        # Image rows go down from the part's top: tile y = 3 is row 252.
        self.assertEqual(tuple(part[252, 5]), self.color(WALL))
        self.assertEqual(tuple(part[252, 6]), self.color(GROUND))
        self.assertEqual(tuple(part[0, 0]), (0, 0, 0, 0))  # sub-map not generated

        # Sub-map (5, 6) is part (1, 1), 64 tiles in and 128 up.
        other = parts[(1, 1)]
        self.assertEqual(tuple(other[255 - 128, 64]), self.color(WALL))
        self.assertEqual(tuple(other[255 - 128, 63]), (0, 0, 0, 0))

    def test_undrawable_tiles_get_the_default(self):
        world = WorldData(submaps={(0, 0): []})
        part = terrain.render_parts(world)[(0, 0)]
        self.assertEqual(tuple(part[255, 0]), tuple(self.colors[gamedata.DEFAULT_TILE]))

    def test_png_round_trip(self):
        image = np.random.default_rng(1).integers(0, 256, (256, 256, 4), dtype=np.uint8)
        self.assertTrue(np.array_equal(decode_png(terrain.encode_png(image)), image))


SAVE = os.environ.get("CKMAP_TEST_WORLD")


@unittest.skipUnless(SAVE, "defina CKMAP_TEST_WORLD=<caminho de um .world.gzip> para testar com um save de verdade")
class RealWorldTest(unittest.TestCase):
    def test_reads_everything(self):
        world = read_world(Path(SAVE))
        self.assertGreater(len(world.submaps), 0)
        self.assertGreater(len(world.objects), 0)
        self.assertEqual(world.unreadable_archetypes, 0)
        self.assertTrue(terrain.markers(world))


if __name__ == "__main__":
    unittest.main()
