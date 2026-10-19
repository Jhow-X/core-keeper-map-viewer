"""Command line: ``python -m ckmapviewer [--save-dir PATH] [--port N] [--no-browser]``."""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

from .saves import default_roots, find_save_dirs
from .server import serve


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ckmapviewer", description="Visualizador dos mapas do Core Keeper no navegador.")
    parser.add_argument("--save-dir", action="append", type=Path, metavar="PASTA",
                        help="pasta de saves do jogo (a pasta \"Core Keeper\" ou a de uma conta, ex. Steam/<id>); pode repetir")
    parser.add_argument("--host", default="127.0.0.1", help="endereço do servidor (padrão: só este computador)")
    parser.add_argument("--port", type=int, default=8765, help="porta (padrão: 8765, ou a próxima livre)")
    parser.add_argument("--no-browser", action="store_true", help="não abre o navegador")
    args = parser.parse_args(argv)

    roots = [path.expanduser() for path in args.save_dir] if args.save_dir else default_roots()
    found = find_save_dirs(roots)
    if not found:
        where = ", ".join(str(root) for root in roots) or "nenhum local padrão encontrado"
        print(f"Nenhuma pasta de saves do Core Keeper encontrada ({where}). Use --save-dir.", file=sys.stderr)
        return 1
    for save_id, path in found:
        print(f"Saves: {path}")
    if not (Path(__file__).with_name("data") / "items.png").is_file():
        print("Ícones dos itens não encontrados: rode `make game-data` para o editor de inventário mostrá-los.")

    server = serve(roots, args.host, args.port)
    host, port = server.server_address[:2]
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}/"
    print(f"Visualizador em {url}  (Ctrl+C para sair)")
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
