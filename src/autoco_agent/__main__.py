"""명령줄. 보통은 `./run.sh`가 부른다.

- `serve`: 서버 실행
- `key [--reset]`: 브라우저 열쇠 출력(없으면 만든다)
- `port-check`: 포트를 이미 누가 쓰면 종료 코드 1
- `health-check`: 포트에서 답하는 서버가 이번 실행(환경변수 nonce)의 서버인지. 0 = 우리, 1 = 아직, 3 = 다른 프로그램
- `open-page`: 열쇠 주소로 넘어가는 짧은 수명의 HTML(600)을 데이터 폴더에 만들고 경로를 출력(열쇠를 `open` argv에 넣지 않으려고)
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time

from autoco_agent.config import Settings, load_settings
from autoco_agent.runtime.datadir import FILE_MODE, apply_private_umask, ensure_key

OPEN_PAGE_PREFIX = "open-"
OPEN_PAGE_STALE_SECONDS = 60.0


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


def _port_check() -> int:
    from autoco_agent.health import port_in_use

    return 1 if port_in_use(load_settings().port) else 0


def _health_check() -> int:
    from autoco_agent.health import check, instance_nonce

    return check(load_settings().port, instance_nonce())


def remove_stale_open_pages(settings: Settings, now: float | None = None) -> None:
    now = time.time() if now is None else now
    for path in settings.data_dir.glob(f"{OPEN_PAGE_PREFIX}*.html"):
        try:
            if now - path.lstat().st_mtime > OPEN_PAGE_STALE_SECONDS:
                path.unlink()
        except OSError:
            continue


def write_open_page(settings: Settings) -> str:
    """열쇠 주소로 바로 넘어가는 HTML을 600으로 만든다(데이터 폴더는 700). 경로를 돌려준다."""
    key = ensure_key(settings)
    remove_stale_open_pages(settings)
    url = f"http://127.0.0.1:{settings.port}/#key={key}"  # 열쇠는 URL-safe base64라 이스케이프가 필요 없다
    html = (
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta name="referrer" content="no-referrer">'
        f'<meta http-equiv="refresh" content="0;url={url}">'
        "<title>autoco-agent</title></head>"
        f"<body><script>location.replace({json.dumps(url)});</script></body></html>\n"
    )
    path = settings.data_dir / f"{OPEN_PAGE_PREFIX}{secrets.token_hex(8)}.html"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(html)
    return str(path)


def _open_page() -> int:
    print(write_open_page(load_settings()))
    return 0


def main(argv: list[str] | None = None) -> int:
    # 데이터 폴더에 새로 생기는 파일(DB WAL·SHM, 로그, 작업 폴더)이 600·700이 되게. run.sh도 umask 077로 띄운다
    apply_private_umask()
    parser = argparse.ArgumentParser(prog="autoco-agent")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="start the local server")
    key = sub.add_parser("key", help="create (if missing) and print the browser key")
    key.add_argument("--reset", action="store_true", help="replace the key (existing sessions stop working)")
    sub.add_parser("port-check", help="exit 1 if the port is already in use")
    sub.add_parser("health-check", help="0 = our server answers, 1 = not ready, 3 = another program answers")
    sub.add_parser("open-page", help="write a short-lived page that redirects to the key URL; print its path")
    args = parser.parse_args(argv)
    if args.command == "key":
        return _key(args.reset)
    if args.command == "port-check":
        return _port_check()
    if args.command == "health-check":
        return _health_check()
    if args.command == "open-page":
        return _open_page()
    return _serve()


if __name__ == "__main__":
    sys.exit(main())
