"""Local web server: the viewer page plus a small JSON API over the save folders."""

from __future__ import annotations

import base64
import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import gamedata, terrain
from .saves import MapCache, MapFormatError, SaveDir, find_save_dirs, load_save_dir
from .world import WorldFormatError, read_world

STATIC = Path(__file__).with_name("static")

STATIC_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}


class WorldCache:
    """Terrain images and markers of each world file, redone when the game saves it again."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[Path, tuple[tuple[int, int], dict]] = {}

    def get(self, path: Path) -> dict:
        stat = path.stat()
        signature = (stat.st_mtime_ns, stat.st_size)
        with self._lock:
            cached = self._entries.get(path)
        if cached and cached[0] == signature:
            return cached[1]
        world = read_world(path)
        parts = terrain.render_parts(world)
        result = {
            "mtime": stat.st_mtime,
            "terrain": [
                {"x": x, "y": y, "png": base64.b64encode(terrain.encode_png(image)).decode("ascii")}
                for (x, y), image in sorted(parts.items())
            ],
            "markers": terrain.markers(world),
            "submaps": len(world.submaps),
        }
        with self._lock:
            self._entries[path] = (signature, result)
        return result


class Library:
    """The save folders found under the roots, re-scanned on request."""

    def __init__(self, roots: list[Path]) -> None:
        self.roots = roots
        self.maps = MapCache()
        self.worlds = WorldCache()
        self._lock = threading.Lock()
        self._saves: list[SaveDir] = []

    def scan(self) -> list[SaveDir]:
        saves = [load_save_dir(save_id, path) for save_id, path in find_save_dirs(self.roots)]
        with self._lock:
            self._saves = saves
        return saves

    def find(self, save_id: str, pick):
        """pick(save) in the named save folder, scanning again once if it isn't there."""
        for attempt in range(2):
            with self._lock:
                save = next((save for save in self._saves if save.id == save_id), None)
            found = pick(save) if save else None
            if found is not None or attempt:
                return found
            self.scan()


def make_handler(library: Library):
    class Handler(BaseHTTPRequestHandler):
        server_version = "CKMapViewer"

        def log_message(self, format, *args):  # noqa: A002 - keeps the console quiet
            pass

        def do_GET(self):
            url = urlparse(self.path)
            query = {key: values[-1] for key, values in parse_qs(url.query).items()}
            try:
                if url.path == "/":
                    self.send_static("index.html")
                elif url.path.startswith("/static/"):
                    self.send_static(url.path[len("/static/"):])
                elif url.path == "/api/saves":
                    self.send_json({"saves": [save.to_json() for save in library.scan()]})
                elif url.path == "/api/gamedata":
                    self.send_json(gamedata.client_tables())
                elif url.path == "/api/map":
                    self.send_map(query, with_images=query.get("images") != "0")
                elif url.path == "/api/world":
                    self.send_world(query)
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def send_map(self, query: dict, with_images: bool):
            source = library.find(query.get("save", ""), lambda save: save.source(query.get("source", "")))
            if source is None or not source.path.exists():
                self.send_json({"error": "Mapa não encontrado."}, HTTPStatus.NOT_FOUND)
                return
            try:
                mtime, parts = library.maps.get(source.path)
            except MapFormatError as error:
                # Usually the game halfway through writing the file; the page retries.
                self.send_json({"error": f"Não deu para ler {source.path.name}: {error}"}, HTTPStatus.SERVICE_UNAVAILABLE)
                return
            body = {"mtime": mtime, "count": len(parts)}
            if with_images:
                body["parts"] = [
                    {
                        "x": part["x"],
                        "y": part["y"],
                        "png": base64.b64encode(part["png"]).decode("ascii"),
                        "time": base64.b64encode(part["time"]).decode("ascii"),
                    }
                    for part in parts
                ]
            self.send_json(body)

        def send_world(self, query: dict):
            world = library.find(query.get("save", ""), lambda save: save.world(query.get("world", "")))
            if world is None or world.world_file is None or not world.world_file.exists():
                self.send_json({"error": "Esse mundo não tem arquivo de mundo."}, HTTPStatus.NOT_FOUND)
                return
            if query.get("images") == "0":
                self.send_json({"mtime": world.world_file.stat().st_mtime})
                return
            try:
                self.send_json(library.worlds.get(world.world_file))
            except (WorldFormatError, OSError, EOFError, ValueError) as error:
                self.send_json({"error": f"Não deu para ler {world.world_file.name}: {error}"}, HTTPStatus.SERVICE_UNAVAILABLE)

        def send_static(self, name: str):
            path = (STATIC / name).resolve()
            if STATIC.resolve() not in path.parents or not path.is_file() or path.suffix not in STATIC_TYPES:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.send_bytes(path.read_bytes(), STATIC_TYPES[path.suffix] + "; charset=utf-8")

        def send_json(self, body, status=HTTPStatus.OK):
            self.send_bytes(json.dumps(body, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

        def send_bytes(self, data: bytes, content_type: str, status=HTTPStatus.OK):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

    return Handler


def serve(roots: list[Path], host: str, port: int) -> ThreadingHTTPServer:
    """Binds the server, trying the next ports if this one is taken."""
    handler = make_handler(Library(roots))
    last_error = None
    for candidate in range(port, port + 20):
        try:
            return ThreadingHTTPServer((host, candidate), handler)
        except OSError as error:
            last_error = error
    raise last_error
