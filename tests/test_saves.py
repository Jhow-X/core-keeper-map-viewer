import gzip
import json
import tempfile
import unittest
from pathlib import Path

from ckmapviewer.saves import MapFormatError, find_save_dirs, fixed_string, load_map, load_save_dir

GUID = "0123456789abcdef0123456789abcdef"


def encode_fixed_string(text: str, capacity: int = 62) -> dict:
    """Like Unity's FixedBytesN: offsetNNNN blocks of 16 (numbered inside from 0), then loose byteNNNN."""
    data = text.encode("utf-8").ljust(capacity, b"\0")
    whole = capacity // 16 * 16
    node = {f"offset{start:04}": {f"byte{i:04}": data[start + i] for i in range(16)} for start in range(0, whole, 16)}
    node.update({f"byte{i:04}": data[i] for i in range(whole, capacity)})
    return {"utf8LengthInBytes": len(text.encode("utf-8")), "bytes": node}


def write_map(path: Path, parts: list[tuple[int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"mapParts": {
        "keys": [{"x": x, "y": y} for x, y in parts],
        "values": [{"png": [137, 80, 78, 71], "timestampPng": []} for _ in parts],
    }}
    path.write_bytes(gzip.compress(json.dumps(body).encode()))


class FixedStringTest(unittest.TestCase):
    def test_round_trip(self):
        for text in ("", "Yana", "Xa Mã", "um nome bem comprido com acentuação"):
            self.assertEqual(fixed_string(encode_fixed_string(text)), text)

    def test_key_order_does_not_matter(self):
        # Sorted keys put byte0016 before offset0000; the decoder must go by the numbers.
        value = {"utf8LengthInBytes": 3, "bytes": dict(sorted({"byte0002": 99, "byte0000": 97, "byte0001": 98}.items(), reverse=True))}
        self.assertEqual(fixed_string(value), "abc")

    def test_not_a_fixed_string(self):
        self.assertEqual(fixed_string(None), "")


class SaveDirTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.save = self.root / "Steam" / "123"
        (self.save / "worldinfos").mkdir(parents=True)
        (self.save / "worldinfos" / "0.worldinfo").write_text(json.dumps({
            "name": "Meu Mundo", "guid": GUID, "seedString": "abc", "mode": 0,
            "creationDate": {"year": 2026, "month": 9, "day": 7}, "bossesKilled": 2,
        }))
        (self.save / "worlds").mkdir()
        (self.save / "worlds" / "0.world.gzip").write_bytes(b"")
        (self.save / "saves").mkdir()
        (self.save / "saves" / "0.json").write_text(json.dumps({
            "characterCustomizationNew": {"name": encode_fixed_string("Yana")},
            "servers": [{"serverGuid": GUID}, {"serverGuid": "f" * 32}],
        }))
        write_map(self.save / "servermaps" / "0.mapparts.gzip", [(0, 0)])
        write_map(self.save / "maps" / "0" / "0.mapparts.gzip", [(0, 0), (-1, 2)])
        write_map(self.save / "maps" / "0" / "1.mapparts.gzip", [(0, 0)])
        write_map(self.save / "maps" / "7" / "0.mapparts.gzip", [(0, 0)])
        # The game's own backups sit next to the real files and must be left out.
        (self.save / "maps" / "0" / "0.mapparts.gzip.pugbackup").write_bytes(b"old")

    def tearDown(self):
        self.temp.cleanup()

    def test_finds_account_folders(self):
        self.assertEqual(find_save_dirs([self.root]), [("Steam/123", self.save)])
        self.assertEqual(find_save_dirs([self.save]), [("123", self.save)])
        self.assertEqual(find_save_dirs([self.root / "nada"]), [])

    def test_groups_maps_by_world(self):
        save = load_save_dir("Steam/123", self.save)
        worlds = {world.key: world for world in save.worlds}
        # The save's own worlds first, then maps of other servers.
        self.assertEqual(list(worlds), ["slot:0", "unknown", f"guid:{'f' * 32}"])

        world = worlds["slot:0"]
        self.assertEqual((world.name, world.created, world.bosses_killed), ("Meu Mundo", "2026-09-07", 2))
        self.assertEqual(world.world_file, self.save / "worlds" / "0.world.gzip")
        self.assertEqual([source.id for source in world.maps], ["server:0", "char:0:0"])
        self.assertEqual(world.maps[1].label, "Yana")
        self.assertTrue(world.to_json()["terrain"])

        remote = worlds[f"guid:{'f' * 32}"]
        self.assertFalse(remote.local)
        self.assertEqual([source.id for source in remote.maps], ["char:0:1"])

        orphan = worlds["unknown"]
        self.assertEqual([source.label for source in orphan.maps], ["Personagem 7 (personagem apagado)"])

        self.assertIs(save.source("char:0:0"), world.maps[1])
        self.assertIs(save.world("slot:0"), world)

    def test_reads_map_parts(self):
        parts = load_map(self.save / "maps" / "0" / "0.mapparts.gzip")
        self.assertEqual([(part["x"], part["y"]) for part in parts], [(0, 0), (-1, 2)])
        self.assertEqual(parts[0]["png"], bytes([137, 80, 78, 71]))

    def test_half_written_map(self):
        path = self.save / "maps" / "0" / "0.mapparts.gzip"
        path.write_bytes(path.read_bytes()[:20])
        with self.assertRaises(MapFormatError):
            load_map(path)


if __name__ == "__main__":
    unittest.main()
