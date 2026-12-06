"""Linux 샌드박스 다리: 새 네트워크 네임스페이스 안 127.0.0.1:<포트>를 바깥 프록시의 유닉스 소켓으로 잇고 명령을 돌린다.

`python -I sandbox_bridge.py <포트> <유닉스 소켓> -- <명령...>`. 명령의 종료 코드로 끝난다.
샌드박스(bwrap) 안에서만 돈다. 표준 라이브러리만 쓴다(패키지 import 없음, `-I`).
"""

from __future__ import annotations

import asyncio
import contextlib
import sys


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while chunk := await reader.read(64 * 1024):
            writer.write(chunk)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        with contextlib.suppress(Exception):
            writer.close()


async def _main(port: int, sock: str, argv: list[str]) -> int:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            up_reader, up_writer = await asyncio.open_unix_connection(sock)
        except OSError:
            writer.close()
            return
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    server = await asyncio.start_server(handle, "127.0.0.1", port)
    proc = await asyncio.create_subprocess_exec(*argv)
    code = await proc.wait()
    server.close()
    return code


def main() -> int:
    if len(sys.argv) < 5 or sys.argv[3] != "--" or not sys.argv[1].isdigit():
        print("usage: sandbox_bridge.py PORT SOCKET -- COMMAND...", file=sys.stderr)
        return 2
    return asyncio.run(_main(int(sys.argv[1]), sys.argv[2], sys.argv[4:]))


if __name__ == "__main__":
    sys.exit(main())
