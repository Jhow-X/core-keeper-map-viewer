import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ckmapviewer import inventory

WOOD, SWORD, HELM = 1610, 8906, 8570
PET_AUX = '{"prefabs":[{"prefabHash":1,"types":[{"stableTypeHash":2,"data":["Fubuki"]}]}]}'


def entry(object_id=0, amount=0, variation=0):
    return {"objectID": object_id, "amount": amount, "variation": variation, "variationUpdateCount": 0}


def save_text(session=True) -> str:
    """A character save shaped like the game's: compact, Unity-style floats, 130 slots."""
    slots = [entry() for _ in range(130)]
    names = [""] * 130
    aux = [{"index": 0, "data": ""} for _ in range(130)]
    slots[0], names[0] = entry(SWORD, 350), "OctarineSword"
    slots[1], names[1], aux[1] = entry(1225, 3631), "PetCat", {"index": 8, "data": PET_AUX}
    slots[2], names[2] = entry(WOOD, 657), "Wood"
    body = (
        '{"version":16,"characterGuid":"abc",'
        f'"inventory":{json.dumps(slots, separators=(",", ":"))},'
        f'"inventoryObjectNames":{json.dumps(names, separators=(",", ":"))},'
        f'"inventoryAuxData":{json.dumps(aux, separators=(",", ":"))},'
        f'"lockedObjects":{json.dumps([False] * 130, separators=(",", ":"))},'
        # JsonUtility digits Python would print differently, and its Infinity.
        '"conditionsList":[{"Id":110,"Value":100,"Duration":0.0,"Timer":-34.849998474121097},{"Id":199,"Value":25,"Duration":Infinity,"Timer":-926.9500122070313}],'
    )
    if session:
        body += '"lastActiveSession":{"Value":{"x":3337416882,"y":1254156441,"z":2914702736,"w":781203030}},'
    return body + '"health":400}'


def unchanged(data):
    return [{"src": i, "id": e["objectID"], "amount": e["amount"], "variation": e["variation"]} for i, e in enumerate(data["inventory"])]


class LayoutTest(unittest.TestCase):
    def test_player_slots(self):
        layout = inventory.LAYOUT
        self.assertEqual(len(layout), 130)
        expected = {
            0: ("hotbar", ()), 49: ("inventory", ()), 51: ("preset1", ("Helm",)), 57: ("preset1", ("Offhand",)),
            58: ("gear", ("Bag",)), 65: ("trash", ()), 66: ("vanity", ("Helm",)), 69: ("preset2", ("Helm",)),
            82: ("preset3", ("Offhand",)), 83: ("gear", ("Pet",)), 84: ("gear", ("Lantern",)),
            86: ("pouch1", ("Pouch",)), 97: ("pouch2", ("Pouch",)), 119: ("pouch4", ("Pouch",)), 129: ("pouch4", ()),
        }
        for index, (group, accepts) in expected.items():
            self.assertEqual((layout[index].group, layout[index].accepts), (group, accepts), index)
        self.assertEqual([slot.index for slot in layout if not slot.editable], [50, 59, 60, 61, 62, 63, 64, 85])

    def test_preset_vanity_mod_slots(self):
        modded = inventory.layout_for(137)
        self.assertEqual([(slot.index, slot.group, slot.accepts) for slot in modded[130:]], [
            (130, "vanity2", ("Helm",)), (131, "vanity2", ("BreastArmor",)), (132, "vanity2", ("PantsArmor",)),
            (133, "vanity3", ("Helm",)), (134, "vanity3", ("BreastArmor",)), (135, "vanity3", ("PantsArmor",)),
            (136, "other", ()),
        ])
        self.assertEqual([slot.group for slot in inventory.layout_for(132)[130:]], ["other", "other"])


class EditTest(unittest.TestCase):
    def setUp(self):
        self.text = save_text()
        self.data = json.loads(self.text)

    def test_no_change_keeps_every_byte_but_the_session(self):
        text = save_text(session=False)
        self.assertEqual(inventory.apply_edit(text, json.loads(text), unchanged(json.loads(text))), text)
        result = inventory.apply_edit(self.text, self.data, unchanged(self.data))
        self.assertEqual(result, self.text.replace('"x":3337416882,"y":1254156441,"z":2914702736,"w":781203030', '"x":0,"y":0,"z":0,"w":0'))

    def test_move_keeps_extra_data_and_replace_drops_it(self):
        wanted = unchanged(self.data)
        wanted[1], wanted[20] = wanted[20], wanted[1]  # move the pet
        wanted[0] = {"src": None, "id": WOOD, "amount": 9999, "variation": 0}  # sword -> wood
        wanted[2] = {**wanted[2], "amount": 9999}
        result = json.loads(inventory.apply_edit(self.text, self.data, wanted))
        self.assertEqual(result["inventory"][20], entry(1225, 3631))
        self.assertEqual(result["inventoryAuxData"][20]["data"], PET_AUX)
        self.assertEqual(result["inventoryObjectNames"][20], "PetCat")
        self.assertEqual(result["inventory"][1], entry())
        self.assertEqual(result["inventoryAuxData"][1], {"index": 0, "data": ""})
        self.assertEqual((result["inventory"][0], result["inventoryObjectNames"][0]), (entry(WOOD, 9999), "Wood"))
        self.assertEqual(result["inventory"][2]["amount"], 9999)
        self.assertIn('"Timer":-34.849998474121097', inventory.apply_edit(self.text, self.data, wanted))

    def test_refuses_broken_edits(self):
        cases = {
            "sword as a helm": (51, {"src": 0, "id": SWORD, "amount": 350, "variation": 0}),
            "stack over 9999": (2, {"src": 2, "id": WOOD, "amount": 10000, "variation": 0}),
            "zero amount": (3, {"src": None, "id": WOOD, "amount": 0, "variation": 0}),
            "unknown object": (3, {"src": None, "id": 4242424, "amount": 1, "variation": 0}),
            "internal slot": (50, {"src": None, "id": WOOD, "amount": 1, "variation": 0}),
            "bad source": (3, {"src": 999, "id": WOOD, "amount": 1, "variation": 0}),
        }
        for name, (index, slot) in cases.items():
            wanted = unchanged(self.data)
            wanted[index] = slot
            with self.subTest(name), self.assertRaises(inventory.InventoryError):
                inventory.apply_edit(self.text, self.data, wanted)
        with self.assertRaises(inventory.InventoryError):
            inventory.apply_edit(self.text, self.data, unchanged(self.data)[:-1])

    def test_helm_fits_helm_slots(self):
        wanted = unchanged(self.data)
        wanted[51] = wanted[66] = {"src": None, "id": HELM, "amount": 90, "variation": 0}
        result = json.loads(inventory.apply_edit(self.text, self.data, wanted))
        self.assertEqual(result["inventoryObjectNames"][51], "SoaringHelm")


class WriteTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.path = root / "saves" / "0.json"
        self.path.parent.mkdir()
        self.path.write_bytes(save_text().encode())
        self.env = mock.patch.dict(os.environ, {"CKMAP_BACKUP_DIR": str(root / "backups")})
        self.env.start()
        self.closed = mock.patch.object(inventory, "game_running", return_value=False)
        self.closed.start()

    def tearDown(self):
        self.closed.stop()
        self.env.stop()
        self.temp.cleanup()

    def test_writes_with_backup(self):
        before = self.path.read_bytes()
        state = inventory.read_inventory(self.path)
        wanted = unchanged(json.loads(before))
        wanted[5] = {"src": None, "id": WOOD, "amount": 3, "variation": 0}
        result = inventory.write_inventory(self.path, "Steam/123", state["signature"], wanted)
        self.assertEqual(Path(result["backup"]).read_bytes(), before)
        self.assertEqual(Path(result["backup"]).parent.name, "Steam_123")
        self.assertEqual(json.loads(self.path.read_bytes())["inventory"][5], entry(WOOD, 3))
        self.assertEqual(result["signature"], inventory.signature(self.path))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])  # no temporary file left

    def test_refuses_stale_page_and_open_game(self):
        wanted = unchanged(json.loads(self.path.read_bytes()))
        with self.assertRaises(inventory.ConflictError):
            inventory.write_inventory(self.path, "x", "1-1", wanted)
        with mock.patch.object(inventory, "game_running", return_value=True), self.assertRaises(inventory.InventoryError):
            inventory.write_inventory(self.path, "x", inventory.signature(self.path), wanted)
        self.assertEqual(self.path.read_bytes(), save_text().encode())


if __name__ == "__main__":
    unittest.main()
