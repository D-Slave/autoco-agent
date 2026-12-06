"""run.sh 준비 확인(`GET /api/health`): 포트에서 답하는 서버가 이번에 띄운 그 서버인지 확인한다.

- run.sh는 실행마다 임의 값(instance nonce)을 만들어 환경변수 `AUTOCO_AGENT_INSTANCE_NONCE`로 서버에 넘긴다.
- 확인하는 쪽은 임의 challenge를 보내고, 서버는 `HMAC-SHA256(nonce, "autoco-agent health v1:" + challenge)`를 돌려준다.
  nonce를 모르는 다른 프로그램은 맞는 값을 만들 수 없다. 브라우저 열쇠와는 관계없는 값이라 열쇠는 드러나지 않는다.
- 이 모듈은 가벼워야 한다(run.sh가 준비될 때까지 여러 번 부른다): 표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import urllib.error
import urllib.request

NONCE_ENV = "AUTOCO_AGENT_INSTANCE_NONCE"
CHALLENGE_PATTERN = re.compile(r"^[0-9a-f]{32,128}$")
NONCE_PATTERN = re.compile(r"^[0-9a-f]{32,128}$")

# health-check 종료 코드
OURS = 0
NOT_READY = 1
FOREIGN = 3


def proof(nonce: str, challenge: str) -> str:
    message = b"autoco-agent health v1:" + challenge.encode("ascii")
    return hmac.new(nonce.encode("ascii"), message, hashlib.sha256).hexdigest()


def instance_nonce() -> str:
    """환경변수의 nonce(모양이 틀리면 빈 값: 확인 불가)."""
    raw = os.environ.get(NONCE_ENV, "").strip()
    return raw if NONCE_PATTERN.match(raw) else ""


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    """누가 이미 듣고 있거나(연결됨) 우리가 바인딩할 수 없으면 True."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((host, port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # uvicorn(asyncio)처럼 SO_REUSEADDR을 켠다(지난 실행의 TIME_WAIT 때문에 거짓 양성이 나지 않게)
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return True
    return False


def check(port: int, nonce: str, timeout: float = 1.0) -> int:
    """OURS: 이번 서버가 답함, NOT_READY: 아직 아무도 답하지 않음, FOREIGN: 다른 무언가가 답함."""
    challenge = secrets.token_hex(32)
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/health?challenge={challenge}",
        headers={"Host": f"127.0.0.1:{port}"},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            body = response.read(4096)
    except urllib.error.HTTPError:
        return FOREIGN  # 답은 했지만 우리 서버의 답이 아님
    except (urllib.error.URLError, OSError):
        return NOT_READY
    try:
        value = json.loads(body)
    except ValueError:
        return FOREIGN
    if not isinstance(value, dict) or value.get("ok") is not True or not nonce:
        return FOREIGN
    instance = value.get("instance")
    if isinstance(instance, str) and hmac.compare_digest(
        instance.encode("utf-8", "replace"), proof(nonce, challenge).encode("ascii")
    ):
        return OURS
    return FOREIGN
