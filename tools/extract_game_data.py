"""Extracts what the viewer needs from an installed Core Keeper into ckmapviewer/data/game_data.json.

- the map colour of each (tileset, tile type), from the TileTypeColorTable asset;
- the ObjectID, Tileset and TileType enums, from Pug.Base.dll;
- English and Brazilian Portuguese names (items, bosses, biomes, map
  markers), from the I2Languages localization asset;
- every item a player can carry (type, stackable, durability, rarity) and
  its icon, from the object prefabs in the game's addressables bundle. The
  icons go to ckmapviewer/data/items.png, which stays out of git: they are
  the game's art.

Run it again after a game update: ``make game-data``. Needs UnityPy and
dnfile (requirements-dev.txt).
"""

from __future__ import annotations

import argparse
import datetime
import json
import struct
import sys
from pathlib import Path

import dnfile
import UnityPy
from PIL import Image

STEAM_LIBRARIES = (
    "~/.steam/steam/steamapps/common/Core Keeper",
    "~/.local/share/Steam/steamapps/common/Core Keeper",
    "C:/Program Files (x86)/Steam/steamapps/common/Core Keeper",
    "~/Library/Application Support/Steam/steamapps/common/Core Keeper",
)

NAME_PREFIXES = ("Items/", "Names/", "BiomeNames/", "MapMarkers/")

LANGUAGES = {"en": "en", "pt-BR": "pt-BR"}

OUT = Path(__file__).resolve().parent.parent / "ckmapviewer" / "data" / "game_data.json"

ITEM_BUNDLE = "defaultlocalgroup_assets_all.bundle"
# Object types that never sit in an inventory.
NOT_ITEMS = {"NonObtainable", "Creature", "PlayerType"}
ATLAS_WIDTH = 512


def find_game() -> Path | None:
    for candidate in STEAM_LIBRARIES:
        path = Path(candidate).expanduser()
        if (path / "CoreKeeper_Data").is_dir():
            return path
    return None


class Reader:
    """Unity's serialized layout: little endian, strings and arrays prefixed by a count, aligned to 4."""

    def __init__(self, data: bytes, at: int = 0) -> None:
        self.data, self.at = data, at

    def int(self) -> int:
        value, = struct.unpack_from("<i", self.data, self.at)
        self.at += 4
        return value

    def string(self) -> str:
        length = self.int()
        if not 0 <= length <= 1 << 20:
            raise ValueError(f"bad string length {length} at {self.at - 4}")
        text = self.data[self.at: self.at + length].decode("utf-8", errors="replace")
        self.at = (self.at + length + 3) // 4 * 4
        return text

    def skip_mono_header(self) -> str:
        """m_GameObject, m_Enabled, m_Script, then the name."""
        self.at = 28
        return self.string()


def mono_behaviours(game: Path, names: set[str]) -> dict[str, bytes]:
    found = {}
    env = UnityPy.load(str(game / "CoreKeeper_Data" / "resources.assets"))
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        raw = obj.get_raw_data()
        try:
            name = Reader(raw).skip_mono_header()
        except (ValueError, struct.error):
            continue
        if name in names and len(raw) > len(found.get(name, b"")):
            found[name] = raw
    missing = names - set(found)
    if missing:
        raise SystemExit(f"Não encontrei {', '.join(sorted(missing))} em resources.assets")
    return found


def tile_colors(raw: bytes) -> list[list[int]]:
    reader = Reader(raw)
    reader.skip_mono_header()
    colors = []
    for _ in range(reader.int()):
        tileset = reader.int()
        for _ in range(reader.int()):
            tile_type = reader.int()
            r, g, b, a = raw[reader.at: reader.at + 4]
            reader.at += 4
            colors.append([tileset, tile_type, r, g, b, a])
    return colors


def localization(raw: bytes) -> dict[str, dict[str, str]]:
    """Picks the terms wanted out of I2's LanguageSourceData: each term is its
    key, a type, then one string per language (and flags we skip)."""
    languages = language_codes(raw)
    wanted = {code: languages.index(code) for code in LANGUAGES.values() if code in languages}
    names: dict[str, dict[str, str]] = {code: {} for code in wanted}
    for prefix in NAME_PREFIXES:
        needle = prefix.encode()
        at = raw.find(needle)
        while at >= 0:
            start = at - 4
            length, = struct.unpack_from("<i", raw, start) if start >= 0 else (0,)
            if 0 < length < 200 and raw[at: at + length].startswith(needle):
                try:
                    reader = Reader(raw, start)
                    term = reader.string()
                    reader.int()  # term type
                    count = reader.int()
                    if count == len(languages) and not term.endswith("Desc"):
                        texts = [reader.string() for _ in range(count)]
                        for code, index in wanted.items():
                            if texts[index]:
                                names[code][term] = texts[index]
                except (ValueError, struct.error):
                    pass
            at = raw.find(needle, at + 1)
    return names


def language_codes(raw: bytes) -> list[str]:
    """The source's languages, in the order each term lists its translations."""
    at = raw.find(b"\x07\x00\x00\x00English\x00\x02\x00\x00\x00en\x00")
    if at < 4:
        raise SystemExit("Lista de idiomas não encontrada no I2Languages")
    reader = Reader(raw, at - 4)
    codes = []
    for _ in range(reader.int()):
        reader.string()  # name
        codes.append(reader.string())
        reader.int()  # flags byte, padded
    return codes


def enums(game: Path, wanted: tuple[str, ...]) -> dict[str, dict[int, str]]:
    pe = dnfile.dnPE(str(game / "CoreKeeper_Data" / "Managed" / "Pug.Base.dll"))
    tables = pe.net.mdtables
    constants = {}
    for constant in tables.Constant:
        parent = constant.Parent
        if parent.table is not None and parent.table.name == "Field":
            value = constant.Value
            raw = getattr(value, "value", value)
            constants[parent.row_index] = int.from_bytes(bytes(raw)[:4].ljust(4, b"\0"), "little", signed=True)
    result: dict[str, dict[int, str]] = {}
    for typedef in tables.TypeDef:
        name = str(typedef.TypeName)
        if name in wanted and name not in result:
            values = {}
            for field in typedef.FieldList:
                field_name = str(field.row.Name)
                if field_name != "value__" and field.row_index in constants:
                    values[constants[field.row_index]] = field_name
            result[name] = values
    missing = set(wanted) - set(result)
    if missing:
        raise SystemExit(f"Enums não encontrados em Pug.Base.dll: {', '.join(sorted(missing))}")
    return result


def item_bundle(game: Path) -> Path:
    aa = game / "CoreKeeper_Data" / "StreamingAssets" / "aa"
    # One folder per build target: StandaloneLinux64, StandaloneWindows64, ...
    for folder in sorted(aa.iterdir()) if aa.is_dir() else []:
        if (folder / ITEM_BUNDLE).is_file():
            return folder / ITEM_BUNDLE
    raise SystemExit(f"{ITEM_BUNDLE} não encontrado em {aa}")


def items(game: Path, object_names: dict[int, str], object_types: dict[int, str], english: dict[str, str]):
    """
    The carriable items, as rows [id, type, stackable, initial amount, rarity,
    icon x, y, w, h], plus the icon atlas. Taken from each object's
    EntityMonoBehaviourData (its ObjectInfo), variation 0 only.
    """
    env = UnityPy.load(str(item_bundle(game)))
    by_path = {obj.path_id: obj for obj in env.objects}
    found: dict[int, tuple[dict, Image.Image]] = {}
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        info = obj.read_typetree().get("objectInfo")
        if not info or info["variation"] != 0 or info["objectID"] in found:
            continue
        name = object_names.get(info["objectID"])
        icon = by_path.get(info["icon"]["m_PathID"])
        if name is None or icon is None or object_types.get(info["objectType"]) in NOT_ITEMS or f"Items/{name}" not in english:
            continue
        # Weapon and tool icons are 40x40 with the art in the middle: keep only the art.
        image = icon.read().image.convert("RGBA")
        bbox = image.getbbox()
        if bbox:
            found[info["objectID"]] = (info, image.crop(bbox))

    # Shelf packing, tallest first; almost every icon is 16x16.
    order = sorted(found, key=lambda object_id: (-found[object_id][1].height, object_id))
    places, x, y, shelf = {}, 0, 0, 0
    for object_id in order:
        image = found[object_id][1]
        if x + image.width > ATLAS_WIDTH:
            x, y, shelf = 0, y + shelf, 0
        places[object_id] = (x, y)
        x += image.width
        shelf = max(shelf, image.height)
    atlas = Image.new("RGBA", (ATLAS_WIDTH, y + shelf))
    rows = []
    for object_id in sorted(found):
        info, image = found[object_id]
        x, y = places[object_id]
        atlas.paste(image, (x, y))
        rows.append([object_id, info["objectType"], int(bool(info["isStackable"])), info["initialAmount"], info["rarity"], x, y, image.width, image.height])
    return rows, atlas


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--game", type=Path, help="pasta do jogo (a que tem CoreKeeper_Data)")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    game = args.game.expanduser() if args.game else find_game()
    if game is None or not (game / "CoreKeeper_Data").is_dir():
        print("Pasta do jogo não encontrada; use --game.", file=sys.stderr)
        return 1

    assets = mono_behaviours(game, {"TileTypeColorTable", "I2Languages"})
    enum_values = enums(game, ("ObjectID", "Tileset", "TileType", "ObjectType", "Rarity"))
    names = localization(assets["I2Languages"])
    objects = enum_values["ObjectID"]
    item_rows, atlas = items(game, objects, enum_values["ObjectType"], names["en"])
    # Only the item names of things that can be on the map.
    item_names = {f"Items/{name}" for name in objects.values()}
    for code in names:
        names[code] = {term: text for term, text in names[code].items() if not term.startswith("Items/") or term in item_names}

    data = {
        "source": {
            "resourcesModified": datetime.datetime.fromtimestamp((game / "CoreKeeper_Data" / "resources.assets").stat().st_mtime).isoformat(timespec="seconds"),
            "extracted": datetime.date.today().isoformat(),
        },
        "tileColors": tile_colors(assets["TileTypeColorTable"]),
        "tilesets": {str(k): v for k, v in sorted(enum_values["Tileset"].items())},
        "tileTypes": {str(k): v for k, v in sorted(enum_values["TileType"].items())},
        "objects": {str(k): v for k, v in sorted(objects.items())},
        "objectTypes": {str(k): v for k, v in sorted(enum_values["ObjectType"].items())},
        "rarities": {str(k): v for k, v in sorted(enum_values["Rarity"].items())},
        # [id, type, stackable, initial amount, rarity, icon x, y, w, h]
        "items": item_rows,
        "iconAtlas": [atlas.width, atlas.height],
        "names": {code: dict(sorted(terms.items())) for code, terms in names.items()},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    atlas.save(args.out.with_name("items.png"), optimize=True)
    print(f"{args.out}: {len(data['tileColors'])} cores, {len(objects)} objetos, {len(item_rows)} itens com ícone, "
          + ", ".join(f"{len(terms)} nomes em {code}" for code, terms in names.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
