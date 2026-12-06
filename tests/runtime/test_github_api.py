"""`gh api --include` 출력 읽기와 오류 분류."""

from __future__ import annotations

from autoco_agent.runtime.github_api import error_of, parse_http, repo_path, with_query


def test_parse_http_multiline_body() -> None:
    lines = [
        "HTTP/2.0 200 OK",
        "Content-Type: application/json",
        "X-Ratelimit-Remaining: 9",
        "{",
        '  "a": 1',
        "}",
    ]
    result = parse_http(lines)
    assert (result.status, result.headers["x-ratelimit-remaining"], result.body) == (
        200,
        "9",
        '{\n  "a": 1\n}',
    )


def test_error_kinds() -> None:
    limited = parse_http(["HTTP/2.0 429 Too Many Requests", "Retry-After: 30", "{}"])
    assert error_of(limited).kind == "rate_limited" and error_of(limited).retry_at is not None
    assert error_of(parse_http(["HTTP/2.0 403 Forbidden", '{"message": "nope"}'])).kind == "failed"
    assert error_of(parse_http(["HTTP/2.0 404 Not Found", "{}"])).kind == "not_found"
    assert error_of(parse_http(["HTTP/2.0 401 Unauthorized", "{}"])).kind == "unavailable"


def test_paths_are_encoded() -> None:
    assert (
        repo_path("octo/x", "contents", "a b/{owner}/c#d") == "repos/octo/x/contents/a%20b/%7Bowner%7D/c%23d"
    )
    assert (
        with_query("search/code", q="x filename:SKILL.md", page=2)
        == "search/code?q=x+filename%3ASKILL.md&page=2"
    )
