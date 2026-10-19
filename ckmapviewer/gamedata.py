"""The game's tables (data/game_data.json, made by tools/extract_game_data.py)
and how the viewer names and groups what it finds in a world."""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path

DATA = Path(__file__).with_name("data") / "game_data.json"

LANGUAGE = "pt-BR"

# Which layer of a tile the map shows, highest first (TileTypeUtility.SurfacePriority).
SURFACE_PRIORITY = (74, 133, 129, 35, 40, 66, 131, 73, 77, 67, 132, 64, 75, 62, 134, 65, 63, 50, 49, 46, 126, 33, 0)

# What the game's map shows inside a sub-map where no layer is drawn: obsidian wall.
DEFAULT_TILE = (2, 35)

# Marker groups: id, label, shown by default.
CATEGORIES = (
    ("core", "Núcleo", True),
    ("boss", "Chefes", True),
    ("place", "Locais", True),
    ("waypoint", "Marcos e portais", True),
    ("merchant", "Mercadores", True),
    ("marker", "Seus marcadores", True),
    ("player", "Jogadores e camas", True),
    ("chest", "Baús", False),
    ("station", "Bancadas e estações", False),
    ("ore", "Depósitos de minério", False),
    ("curiosity", "Curiosidades", False),
)

STATIONS = {
    "CookingPot", "AlchemyTable", "AutomationTable", "CartographyTable", "DistilleryTable", "ElectronicsTable",
    "KeyCraftingTable", "PaintersTable", "TableSaw", "SeedExtractor", "Carpenter", "SmelterKiln", "Kiln1",
    "Kiln2", "EggIncubator", "GlassSmelter", "SalvageAndRepairStation", "UpgradeForge", "FuryForge", "RailwayForge",
}

CURIOSITIES = {
    "MeteorRock", "Geyser", "ChronicleGallery", "BrokenCore", "AncientForge", "CavelingShipBeached", "MammothFossil",
    "OceanKingFossil", "MysteriousIdol", "CicadaBurrow", "TitanShrine",
}

# Named places the world saves (DungeonNameSerializedCD): category and a name term, or a label.
SCENES = {
    "StartRoom": ("core", "MapMarkers/TheCore"),
    "SlimeBoss": ("boss", "Names/SlimeBoss"),
    "LarvaBossSpawn": ("boss", "Names/LarvaBoss"),
    "LarvaHiveBossDungeon": ("boss", "Names/LarvaHiveBoss"),
    "ShamanBossRoom": ("boss", "Names/ShamanBoss"),
    "PoisonSlimeBossDungeon": ("boss", "Names/PoisonSlimeBoss"),
    "SlipperySlimeBossDungeon": ("boss", "Names/SlipperySlimeBoss"),
    "LavaSlimeBossDungeon": ("boss", "Names/LavaSlimeBoss"),
    "BirdBoss": ("boss", "Names/BirdBoss"),
    "OctopusBossArea": ("boss", "Names/OctopusBoss"),
    "ScarabBossArea": ("boss", "Names/ScarabBoss"),
    "WallBossArea": ("boss", "Names/WallBoss"),
    "CavelingMerchantRoom": ("merchant", "Items/CavelingMerchant"),
    "FishingMerchantArea": ("merchant", "Items/FishingMerchant"),
    "CrystalMerchantScene": ("merchant", "Items/CrystalMerchant"),
    "ShrineRoom": ("place", "Names/TitanShrine"),
    "AncientMaze": ("place", "Labirinto Ancestral"),
    "CicadaNatureBurrow": ("place", "Toca de cigarras"),
    "AbioticFactorScene": ("place", "Instalação do Abiotic Factor"),
    "BigCityDungeon": ("place", "Cidade Ancestral"),
    "MainMoldDungeon": ("place", "Masmorra do Mofo"),
    "DesertMazeDungeonPrince": ("place", "Labirinto do Deserto"),
    "AncientForgeDungeon": ("place", "Forja Ancestral"),
    "MossDungeon": ("place", "Masmorra do Musgo"),
    "AmberBoulderScene": ("place", "Rocha de âmbar"),
    "NatureStatueRoom": ("place", "Sala da estátua"),
    "WorshipMuralNature": ("place", "Mural de adoração"),
    "BindingStringScene": ("place", "Fio do destino"),
}

# Tilesets the map can show, in Portuguese; others get their enum name spelled out.
TILESET_LABELS = {
    "Dirt": "BiomeNames/Slime", "Clay": "BiomeNames/Larva", "Stone": "BiomeNames/Stone", "Nature": "BiomeNames/Nature",
    "Sea": "BiomeNames/Sea", "Desert": "BiomeNames/Desert", "Crystal": "BiomeNames/Crystal", "Passage": "BiomeNames/Passage",
    "Excavation": "BiomeNames/Excavation", "GrimyStone": "BiomeNames/Great Wall",
    "Obsidian": "Obsidiana", "Lava": "Lava", "Mold": "Mofo", "LarvaHive": "Colmeia de larvas", "Sand": "Areia",
    "Turf": "Grama", "Meadow": "Prado", "Snow": "Neve", "Alien": "Tecnologia alienígena", "Moss": "Musgo",
    "Oasis": "Oásis", "DarkStone": "Pedra escura", "Eerie": "Sinistro", "City": "Cidade ancestral",
    "DesertTemple": "Templo do deserto", "DesertTemple2": "Templo do deserto", "Explosive": "Explosivo",
    "NaturalExplosive": "Explosivo natural", "ExplosiveForest": "Floresta explosiva", "ExplosiveDesert": "Deserto explosivo",
    "Extras": "Diversos", "ExcavationDungeon": "Masmorra de escavação", "ExcavationRock": "Rocha de escavação",
    "ExcavationBorder": "Borda da escavação", "ExcavationVoid": "Vazio",
}

TILE_TYPE_LABELS = {
    "none": "Vazio", "pit": "Abismo", "wall": "Parede", "roofHole": "Buraco no teto", "thinWall": "Parede fina",
    "ground": "Chão", "dugUpGround": "Terra arada", "wateredGround": "Terra regada", "circuitPlate": "Placa de circuito",
    "ancientCircuitPlate": "Placa de circuito ancestral", "floor": "Piso", "bridge": "Ponte", "fence": "Cerca",
    "rug": "Tapete", "rail": "Trilho", "greatWall": "Grande Muralha", "litFloor": "Piso iluminado",
    "looseFlooring": "Piso solto", "water": "Água", "ore": "Minério", "bigRoot": "Raiz grande",
    "groundSlime": "Gosma", "ancientCrystal": "Cristal ancestral", "chrysalis": "Crisálida",
}

COLORS = {
    "BaseBuilding": "Construção", "Glass": "Vidro", "Basebuilding": "Construção",
}


@functools.lru_cache(maxsize=1)
def load() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def tile_colors() -> dict[tuple[int, int], tuple[int, int, int, int]]:
    return {(tileset, tile_type): (r, g, b, a) for tileset, tile_type, r, g, b, a in load()["tileColors"]}


def text(term: str) -> str | None:
    names = load()["names"]
    return names.get(LANGUAGE, {}).get(term) or names.get("en", {}).get(term)


def spelled_out(name: str) -> str:
    """CopperOreBoulder -> Copper Ore Boulder."""
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)
    return words.replace("_", " ").strip()


def tileset_label(name: str) -> str:
    label = TILESET_LABELS.get(name)
    if label:
        return (text(label) or spelled_out(name)) if "/" in label else label
    for prefix, kind in COLORS.items():
        if name.startswith(prefix):
            return f"{kind} ({spelled_out(name[len(prefix):]).lower() or 'básica'})"
    return spelled_out(name)


def object_category(name: str) -> str | None:
    if name == "TheCore":
        return "core"
    if name in ("MapMarker", "MapMarkerCoreAttention"):
        return "marker"
    if name in ("Player", "Bed", "PlayerGrave"):
        return "player"
    if name == "WayPoint" or name.endswith("Portal"):
        return "waypoint"
    if name.endswith("Merchant"):
        return "merchant"
    if name.endswith("OreBoulder") or name == "AmberBoulder":
        return "ore"
    if name.endswith("Chest"):
        return "chest"
    if name in STATIONS or name.endswith(("WorkBench", "Workbench", "Anvil", "Furnace")):
        return "station"
    if name in CURIOSITIES or "Mural" in name or name.endswith(("BossStatue", "Fossil")):
        return "curiosity"
    if re.search(r"Boss(Desert|Nature|Sea|Void)?$", name) or name.endswith("BossSpawnLocation"):
        return "boss"
    return None


def object_label(name: str, category: str) -> str:
    if name == "TheCore":
        return text("MapMarkers/TheCore") or "O Núcleo"
    if name == "Player":
        return "Jogador (onde saiu do jogo)"
    if name == "MapMarker":
        return "Marcador"
    if name == "PlayerGrave":
        return text("Items/PlayerGrave") or "Túmulo de jogador"
    if category == "boss":
        boss = name.removesuffix("SpawnLocation")
        label = text(f"Names/{boss}") or spelled_out(boss)
        return label if boss == name else f"{label} (local de invocação)"
    return text(f"Items/{name}") or spelled_out(name)


def scene_marker(scene: str) -> tuple[str, str]:
    """A named place: (category, label)."""
    base = re.sub(r"\d+$", "", scene)
    category, label = SCENES.get(scene) or SCENES.get(base) or ("place", spelled_out(base))
    if "/" in label:
        label = text(label) or spelled_out(base)
    return category, label


def client_tables() -> dict:
    """What the page needs to name what's under the cursor and to draw the legend."""
    data = load()
    tilesets, tile_types = data["tilesets"], data["tileTypes"]
    return {
        "categories": [{"id": id_, "label": label, "visible": visible} for id_, label, visible in CATEGORIES],
        "tiles": [
            [r, g, b, tileset_label(tilesets.get(str(tileset), str(tileset))), TILE_TYPE_LABELS.get(tile_types.get(str(tile_type), ""), tile_types.get(str(tile_type), ""))]
            for tileset, tile_type, r, g, b, a in data["tileColors"] if a
        ],
        "biomes": [
            {"label": tileset_label(name), "color": color}
            for name in ("Dirt", "Clay", "Stone", "Nature", "Sea", "Desert", "Crystal", "Passage", "Lava", "GrimyStone")
            for color in [biome_color(name)] if color
        ],
    }


def biome_color(tileset_name: str) -> list[int] | None:
    ids = {v: int(k) for k, v in load()["tilesets"].items()}
    colors = tile_colors()
    tileset = ids.get(tileset_name)
    for tile_type in (35, 46, 74):  # wall (what most of a biome looks like on the map), ground, great wall
        if (tileset, tile_type) in colors:
            return list(colors[(tileset, tile_type)][:3])
    return None
