"""명령줄: `python -m autoco_agent serve | key [--reset]`. 보통은 `./run.sh`가 부른다."""

from __future__ import annotations

import argparse
import sys

from autoco_agent.config import load_settings
from autoco_agent.runtime.datadir import ensure_key


def _serve() -> int:
    import uvicorn

    from autoco_agent.api.app import create_app

    settings = load_settings()
    ensure_key(settings)
    app = create_app(settings)
    # 127.0.0.1에만 연다(설계 4장). 프록시 헤더를 믿지 않는다
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        log_level="info",
        proxy_headers=False,
        server_header=False,
        access_log=False,
    )
    return 0


def _key(reset: bool) -> int:
    settings = load_settings()
    print(ensure_key(settings, reset=reset))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autoco-agent")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="start the local server")
    key = sub.add_parser("key", help="create (if missing) and print the browser key")
    key.add_argument("--reset", action="store_true", help="replace the key (existing sessions stop working)")
    args = parser.parse_args(argv)
    if args.command == "key":
        return _key(args.reset)
    return _serve()


if __name__ == "__main__":
    sys.exit(main())
