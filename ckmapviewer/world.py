"""Reads a Core Keeper world file (``worlds/<slot>.world.gzip``).

The file is a Unity Entities world (the "DOTSBIN" format of
``Unity.Entities.SerializeUtility``), Brotli- or gzip-compressed. It holds
the terrain the game has generated so far - in sub-maps of 64x64 tiles, one
bit mask per tile layer - plus every saved object, each with an ObjectID and
a position. Areas never generated aren't in the file: the game builds them
from the seed when a player gets close.

Entities sit in 16 KiB chunks laid out like Unity does at runtime: each
component as an array, in "memory order", sized for the chunk's capacity.
Type names are stripped from the build, so types are known by their stable
hash (TYPES); for the few unknown ones the layout is solved by trying sizes
until the chunk data checks out (see _solve_layout).
"""

from __future__ import annotations

import gzip
import itertools
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

try:
    import brotli
except ImportError:  # pragma: no cover - listed in the requirements
    brotli = None

SUBMAP_SIZE = 64
CHUNK_SIZE = 16 * 1024
CHUNK_HEADER = 64
CHUNK_BUFFER = CHUNK_SIZE - CHUNK_HEADER
MAX_CHUNK_CAPACITY = 128
BUFFER_HEADER = 16
DEFAULT_BUFFER_BYTES = 128
ENTITY_SIZE = 8

# Hash128 node ids of SerializeUtility, as the file stores them.
ARCHETYPES_NODE = "F5364E1CCB62466A9883F6F9554D4F0C"
CHUNKS_NODE = "2EA7CE3325F04D7A84CEAB46790C628A"
BUFFER_DATA_NODE = "E33124BFAC2649D792DE36E4611DDD70"

# Stable type hash -> (name, kind, size, forced memory ordering, internal buffer capacity).
# Size is the struct size, or the element size for a buffer. From the game's
# serialized components ([OverrideTypeHash] / [ForcedMemoryOrdering]).
TYPES = {
    7474316307185981995: ("ActiveEquipmentPresetSerializedCD", "component", 4, 8843759668018188945, None),
    11777205729214706712: ("AuthorSerializedCD", "component", 64, None, None),
    4485583542073257979: ("BreedStateSerializedCD", "component", 4, 18362501804100791937, None),
    3386982922340789878: ("BreedToggleSerializedCD", "component", 4, None, None),
    13551751101155193141: ("CharacterGuidSerializedCD", "component", 16, 15774323510541663350, None),
    10437320314668727757: ("ClaimedByCharacterGuidSerializedCD", "component", 16, 2590167599983830990, None),
    5201058450301913387: ("ClaimedByPlayerGuidSerializedCD", "component", 16, 1526787339524341736, None),
    10190325920577701639: ("ConditionsSerializedBuffer", "buffer", 16, 6682437030782645294, None),
    14567693678096925962: ("ContainedObjectsAuxIndexSerializedBuffer", "buffer", 4, 4323303741478397406, None),
    8817826183114497276: ("ContainedObjectsSerializedBuffer", "buffer", 12, 4322402440950630264, None),
    8366066289921811853: ("CraftingSerializedCD", "component", 8, 8527608949938564408, None),
    1820367538491280042: ("CustomSceneObjectSerializedCD", "component", 0, 13374821791400726150, None),
    14841664605717691252: ("CustomSceneSerializedCD", "component", 32, 9553928676620345146, None),
    2145835212504974577: ("DescriptionSerializedBuffer", "buffer", 1, None, None),
    12149353869256961210: ("DropsLootSerializedBuffer", "buffer", 8, 2075879875591593823, None),
    9668443093423200302: ("DungeonNameSerializedCD", "component", 32, 2626522292662886804, None),
    4073445497772281464: ("GrowingSerializedCD", "component", 8, 12343954618917922255, None),
    5806688351848277550: ("HasBeenDiscoveredSerializedCD", "component", 0, 12208087281339309002, None),
    9718905805775528276: ("HealthSerializedCD", "component", 4, 1933861636573918204, None),
    5988274651001308395: ("HungerSerializedCD", "component", 4, 3874981196126545681, None),
    17365962714334043572: ("InventoryAuxDataSerializedCD", "component", 8, 12585783299483863923, None),
    3317929161124881020: ("KilledEnemiesSerializedBuffer", "buffer", 12, 15231150560887796728, None),
    403069636633487013: ("LastUpdateTimeSerializedCD", "component", 8, None, None),
    15506877059273323975: ("LootTableSerializedCD", "component", 4, 10675777891542292791, None),
    18221140013894219486: ("NameSerializedCD", "component", 64, 9923282613123898873, None),
    1510908940499422986: ("ObjectDataSerializedCD", "component", 12, 4854830781492898327, None),
    1301047133137499053: ("PaintableObjectSerializedCD", "component", 4, 2406913203039094111, None),
    12052904543115273478: ("PetSkinSerializedCD", "component", 4, 13695103918181693450, None),
    12451587167075373321: ("PheromoneSerializedCD", "component", 72, 664105384916819263, None),
    10013189682066215614: ("PlantSerializedCD", "component", 8, None, None),
    13313812645501089251: ("PlayerGuidSerializedCD", "component", 16, 2238760741437376544, None),
    2024114433828824476: ("PlayerSerializedCD", "component", 16, 16104261336207737813, None),
    7953502142579949517: ("RotationSerializedCD", "component", 12, 14048376630969704601, None),
    9865552183794383597: ("ScannedObjectSerializedCD", "component", 0, 14914280361071134031, None),
    13966412220673641327: ("ServerGuidCD", "component", 16, 15786110304336860764, None),
    10614695436265067493: ("ServerSeedCD", "component", 4, 12990756329374269695, None),
    9457240999318900283: ("SnakeBossSegmentSerializedCD", "component", 8, 17952618990926802762, None),
    8528839500490394020: ("SpawnPointCD", "component", 12, 2077958247423801706, None),
    16649060195170287046: ("SpawnedAreaSerializedCD", "component", 16, None, None),
    8960563578729339433: ("SubMapLayerSerializedBuffer", "buffer", 520, 17385121593422961126, 0),
    13163596565325215301: ("SubMapSerializedCD", "component", 8, 18314970738154257525, None),
    3873562367253663128: ("TalentsSerializedCD", "buffer", 8, 16038764625220822319, None),
    13321463714558854008: ("TheGreatWallStatusSerializedCD", "component", 1, 2777190051010392676, None),
    5560902727204706568: ("Translation", "component", 12, 11830366659655493054, None),
    12956612845000496674: ("WorldCreationVersionSerializedCD", "component", 4, None, None),
    10566025800295907343: ("WorldGenerationParametersSerializedCD", "component", 8, 2837500352478684416, None),
    15984297898415659816: ("WorldGenerationTypeCD", "component", 4, 6188522237308276814, None),
    8017971940887369152: ("WorldVersionSerializedCD", "component", 4, 3060899870865786024, None),
}

# Sizes in chunk tried for a type the table doesn't know.
UNKNOWN_COMPONENT_SIZES = (0, 4, 8, 12, 16, 20, 24, 32)
UNKNOWN_BUFFER_SIZES = (0, 136, 144, 128, 16)


class WorldFormatError(Exception):
    pass


@dataclass
class WorldData:
    # (sub-map x, sub-map y) -> list of (tileset, tile type, 64x64 bool mask indexed [y][x])
    submaps: dict[tuple[int, int], list[tuple[int, int, np.ndarray]]] = field(default_factory=dict)
    # object id, amount, variation, x, y (tile coordinates)
    objects: list[tuple[int, int, int, float, float]] = field(default_factory=list)
    # dungeon name, x, y
    dungeons: list[tuple[str, float, float]] = field(default_factory=list)
    unreadable_archetypes: int = 0


def decompress(data: bytes) -> bytes:
    if data[:8] == b"DOTSBIN!":
        return data
    if data[:2] == b"\x1f\x8b":
        return gzip.decompress(data)
    if brotli is None:
        raise WorldFormatError("o arquivo do mundo usa Brotli; instale o pacote 'brotli'")
    try:
        return brotli.decompress(data)
    except brotli.error as error:
        raise WorldFormatError(f"não deu para descompactar: {error}") from error


def _node_id(raw: bytes) -> str:
    # Hash128 stores 4 uints; Unity's hex form writes each byte low nibble first.
    return "".join(f"{b & 0xF:X}{b >> 4:X}" for b in raw)


def _nodes(data: bytes) -> dict[str, tuple[int, int]]:
    """Every node of the file, by id: (data offset, data size)."""
    if data[:8] != b"DOTSBIN!":
        raise WorldFormatError("não é um arquivo de mundo do Unity (DOTSBIN)")
    first_count, = struct.unpack_from("<i", data, 96)
    nodes_offset, = struct.unpack_from("<q", data, 104)
    found = {}

    def walk(at: int) -> int:
        base = nodes_offset + at
        size, next_sibling, children = struct.unpack_from("<iii", data, base + 24)
        data_offset, data_size = struct.unpack_from("<qq", data, base + 56)
        found[_node_id(data[base + 8: base + 24])] = (data_offset, data_size)
        child = at + size
        for _ in range(children):
            child = walk(child)
        return next_sibling if next_sibling >= 0 else child

    at = 0
    for _ in range(first_count):
        at = walk(at)
    return found


def _align(value: int) -> int:
    return (value + 63) // 64 * 64


def _size_in_chunk(kind: str, size: int, capacity: int | None) -> int:
    if kind != "buffer":
        return size
    if capacity is None:
        capacity = DEFAULT_BUFFER_BYTES // size
    return BUFFER_HEADER + capacity * size


@dataclass
class _Layout:
    capacity: int
    offsets: dict[int, int]  # type hash -> offset in the chunk buffer
    sizes: dict[int, int]  # type hash -> size in chunk
    buffers: list[int]


def _layout(types: list[int], sizes: dict[int, int], kinds: dict[int, str]) -> _Layout | None:
    """Unity's chunk layout: capacity from the sizes, arrays in memory order."""
    entries = [(0, ENTITY_SIZE)] + [(t, sizes[t]) for t in types if sizes[t] > 0]
    total = sum(size for _, size in entries)
    capacity = min(MAX_CHUNK_CAPACITY, CHUNK_BUFFER // total)
    while capacity > 0 and sum(_align(size * capacity) for _, size in entries) > CHUNK_BUFFER:
        capacity -= 1
    if capacity <= 0:
        return None

    def order(t: int):
        known = TYPES.get(t)
        forced = known[3] if known else None
        return (kinds[t] == "buffer", forced if forced is not None else t)

    offsets, used = {0: 0}, _align(ENTITY_SIZE * capacity)
    for t, size in sorted(entries[1:], key=lambda entry: order(entry[0])):
        offsets[t] = used
        used += _align(size * capacity)
    return _Layout(capacity, offsets, {0: ENTITY_SIZE, **{t: s for t, s in entries[1:]}}, [t for t in types if kinds[t] == "buffer" and sizes[t] > 0])


def _fits(layout: _Layout, chunks: list[tuple[bytes, int, list[tuple[int, bytes]]]]) -> bool:
    """Whether chunk data agrees with a layout: unused slots zeroed, buffers where the records say."""
    for chunk, count, records in chunks:
        if count > layout.capacity:
            return False
        ends = []
        for t, offset in layout.offsets.items():
            size = layout.sizes[t]
            used_end = offset + size * count
            array_end = offset + _align(size * layout.capacity)
            if any(chunk[used_end:array_end]):
                return False
            ends.append(array_end)
        if any(chunk[max(ends):CHUNK_BUFFER]):
            return False
        for chunk_offset, _ in records:
            if not any(
                0 <= chunk_offset - layout.offsets[t] < layout.sizes[t] * count
                and (chunk_offset - layout.offsets[t]) % layout.sizes[t] == 0
                for t in layout.buffers
            ):
                return False
        if 1510908940499422986 in layout.offsets and count:
            ids = np.frombuffer(chunk, "<i4", count * 3, layout.offsets[1510908940499422986]).reshape(count, 3)
            if (ids[:, 0] <= 0).any() or (ids[:, 0] > 100000).any() or (ids[:, 1] < 0).any():
                return False
        if 5560902727204706568 in layout.offsets and count:
            position = np.frombuffer(chunk, "<f4", count * 3, layout.offsets[5560902727204706568]).reshape(count, 3)
            if not np.isfinite(position).all() or (np.abs(position) > 1e6).any():
                return False
    return True


def _solve_layout(types: list[int], chunks) -> _Layout | None:
    kinds, known_sizes, unknown = {}, {}, []
    for t in types:
        info = TYPES.get(t)
        if info:
            kinds[t] = info[1]
            known_sizes[t] = _size_in_chunk(info[1], info[2], info[4])
        else:
            unknown.append(t)
    # An unknown type's group (component, buffer or zero-sized tag) follows from
    # where it sits: archetype types are sorted by type index, whose high bits
    # are those flags.
    options = []
    for t in unknown:
        position = types.index(t)
        after_buffer = any(kinds.get(other) == "buffer" for other in types[:position])
        before_component = any(kinds.get(other) == "component" and known_sizes[other] > 0 for other in types[position + 1:])
        choices = []
        if not after_buffer:
            choices += [("component", size) for size in UNKNOWN_COMPONENT_SIZES if size or not before_component]
        if not before_component:
            choices += [("buffer", size) for size in UNKNOWN_BUFFER_SIZES if size]
            choices.append(("component", 0))
        options.append(choices)
    # Simplest guess first: sparse chunks can't rule out every larger one.
    combinations = sorted(itertools.product(*options), key=lambda combo: (sum(size > 0 for _, size in combo), sum(size for _, size in combo)))
    for combination in combinations:
        sizes, kinds_now = dict(known_sizes), dict(kinds)
        for t, (kind, size) in zip(unknown, combination):
            sizes[t], kinds_now[t] = size, kind
        layout = _layout(types, sizes, kinds_now)
        if layout and _fits(layout, chunks):
            return layout
    return None


def read_world(path: Path) -> WorldData:
    data = decompress(path.read_bytes())
    nodes = _nodes(data)
    try:
        archetypes_at, _ = nodes[ARCHETYPES_NODE]
        chunks_at, chunks_size = nodes[CHUNKS_NODE]
        buffers_at, _ = nodes[BUFFER_DATA_NODE]
    except KeyError as error:
        raise WorldFormatError("faltam partes do arquivo de mundo") from error

    at = archetypes_at
    type_count, = struct.unpack_from("<i", data, at)
    hashes = struct.unpack_from(f"<{type_count}Q", data, at + 4)
    at += 4 + 8 * type_count
    archetype_count, = struct.unpack_from("<i", data, at)
    at += 4
    archetypes = []
    for _ in range(archetype_count):
        _, count = struct.unpack_from("<ii", data, at)
        indices = struct.unpack_from(f"<{count}i", data, at + 8)
        at += 8 + 4 * count
        archetypes.append([hashes[i & 0xFFFFFF] for i in indices])

    by_archetype: dict[int, list] = {}
    at = buffers_at + 4
    for c in range(chunks_size // CHUNK_SIZE):
        base = chunks_at + c * CHUNK_SIZE
        archetype, = struct.unpack_from("<i", data, base)
        count, = struct.unpack_from("<i", data, base + 16)
        records_count, = struct.unpack_from("<i", data, at)
        at += 4
        records = []
        for _ in range(records_count):
            offset, size = struct.unpack_from("<ii", data, at)
            records.append((offset, data[at + 8: at + 8 + size]))
            at += 8 + size
        by_archetype.setdefault(archetype, []).append((data[base + CHUNK_HEADER: base + CHUNK_SIZE], count, records))

    world = WorldData()
    for index, chunks in by_archetype.items():
        types = archetypes[index]
        wanted = {13163596565325215301, 1510908940499422986, 9668443093423200302}
        if not wanted & set(types) or 5560902727204706568 not in types:
            continue
        layout = _solve_layout(types, chunks)
        if layout is None:
            world.unreadable_archetypes += 1
            continue
        for chunk, count, records in chunks:
            if count:
                _read_chunk(world, layout, chunk, count, records)
    return world


def _read_chunk(world: WorldData, layout: _Layout, chunk: bytes, count: int, records) -> None:
    offsets = layout.offsets
    position = np.frombuffer(chunk, "<f4", count * 3, offsets[5560902727204706568]).reshape(count, 3)
    if 13163596565325215301 in offsets:
        index = np.frombuffer(chunk, "<i4", count * 2, offsets[13163596565325215301]).reshape(count, 2)
        layer_offset = offsets[8960563578729339433]
        for chunk_offset, payload in records:
            entity = (chunk_offset - layer_offset) // BUFFER_HEADER
            if not 0 <= entity < count:
                continue
            length, = struct.unpack_from("<i", chunk, chunk_offset + 8)
            layers = []
            for k in range(min(length, len(payload) // 520)):
                tileset, tile_type = struct.unpack_from("<ii", payload, k * 520)
                bits = np.frombuffer(payload, np.uint8, 512, k * 520 + 8)
                layers.append((tileset, tile_type, np.unpackbits(bits, bitorder="little").reshape(64, 64).astype(bool)))
            world.submaps[(int(index[entity, 0]), int(index[entity, 1]))] = layers
    if 1510908940499422986 in offsets:
        objects = np.frombuffer(chunk, "<i4", count * 3, offsets[1510908940499422986]).reshape(count, 3)
        for i in range(count):
            # The game's 2D plane is x/z.
            world.objects.append((int(objects[i, 0]), int(objects[i, 1]), int(objects[i, 2]), float(position[i, 0]), float(position[i, 2])))
    if 9668443093423200302 in offsets:
        names = offsets[9668443093423200302]
        for i in range(count):
            length, = struct.unpack_from("<H", chunk, names + 32 * i)
            name = chunk[names + 32 * i + 2: names + 32 * i + 2 + min(length, 29)].decode("utf-8", errors="replace")
            world.dungeons.append((name, float(position[i, 0]), float(position[i, 2])))
