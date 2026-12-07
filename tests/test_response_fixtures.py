"""Replay labelled Spotify responses through the public CLI without network."""

import json
import pathlib

import httpx
import pytest
import respx
import yaml

from spotify_dashboards import creator, getter, spotify

_FIXTURES = pathlib.Path(__file__).with_name("fixtures") / "spotify"
_ARTIST = "0vLsqW05dyLvjuKKftAEGA"
_ENDPOINT = f"https://api.spotify.com/v1/artists/{_ARTIST}/albums"
_TOKEN = "SENTINEL-REPLAY-TOKEN-DO-NOT-STORE"
_SECRET = "SENTINEL-REPLAY-SECRET-DO-NOT-STORE"
_CLIENT = "SENTINEL-REPLAY-CLIENT-DO-NOT-STORE"
_NESTED = "SENTINEL-REPLAY-NESTED-DO-NOT-STORE"


def _fixture(name: str) -> dict:
    return json.loads((_FIXTURES / f"{name}.json").read_text("utf-8"))


@pytest.fixture
def replay_http(monkeypatch):
    now = [0.0]

    def sleep(seconds: float) -> None:
        now[0] += seconds

    monkeypatch.setattr(spotify, "_sleep", sleep)
    monkeypatch.setattr(spotify, "_monotonic", lambda: now[0])
    with respx.mock(assert_all_mocked=True, assert_all_called=True) as router:
        yield router


def _token_reply() -> httpx.Response:
    fixture = _fixture("captured-token")
    body = fixture["body"]
    body["access_token"] = _TOKEN
    return httpx.Response(fixture["status"], json=body)


def _arguments(output: pathlib.Path, level: str = "TRACE") -> list[str]:
    return [
        f"https://open.spotify.com/artist/{_ARTIST}",
        "--output",
        str(output),
        "--client-id",
        _CLIENT,
        "--client-secret",
        _SECRET,
        "--verbose",
        "--log-level",
        level,
    ]


def _creator_arguments(
    albums: pathlib.Path, output: pathlib.Path, level: str = "TRACE"
) -> list[str]:
    return [
        str(albums),
        "--output",
        str(output),
        "--verbose",
        "--log-level",
        level,
    ]


def test_captured_page_then_quota_error_preserves_existing_collection(
    tmp_path: pathlib.Path,
    capsys,
    replay_http,
) -> None:
    page = _fixture("captured-albums")
    quota = _fixture("captured-quota")
    replay_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=_token_reply()
    )
    first = replay_http.get(f"{_ENDPOINT}?include_groups=album&limit=1").mock(
        return_value=httpx.Response(page["status"], json=page["body"])
    )
    second = replay_http.get(page["body"]["next"]).mock(
        return_value=httpx.Response(quota["status"], json=quota["body"])
    )
    albums = tmp_path / "albums.json"
    original = b'{"previous": "collection"}\n'
    albums.write_bytes(original)
    assert getter.main([*_arguments(albums), "--album-limit", "1", "-f"]) == 1
    captured = capsys.readouterr()
    assert albums.read_bytes() == original
    assert first.call_count == second.call_count == 1
    assert captured.err == (
        "Spotify returned HTTP 429 with a missing or invalid Retry-After "
        f"header: GET api.spotify.com/v1/artists/{_ARTIST}/albums.\n"
    )
    assert '"total": 128' in captured.out
    assert '"reason": "QUOTA_EXCEEDED"' in captured.out
    for secret in (_TOKEN, _CLIENT, _SECRET):
        assert secret not in captured.out + captured.err


def test_synthetic_market_pages_publish_exact_dashboard(
    tmp_path: pathlib.Path,
    capsys,
    replay_http,
) -> None:
    pages = _fixture("synthetic-pages")["pages"]
    replay_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=_token_reply()
    )
    replay_http.get(f"{_ENDPOINT}?include_groups=album&limit=2&market=DE").mock(
        return_value=httpx.Response(pages[0]["status"], json=pages[0]["body"])
    )
    replay_http.get(f"{_ENDPOINT}?offset=2&limit=2&market=DE").mock(
        return_value=httpx.Response(pages[1]["status"], json=pages[1]["body"])
    )
    cover = "https://i.scdn.co/image/replay-cover"
    albums = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    assert (
        getter.main(
            [
                *_arguments(albums),
                "--market",
                "DE",
                "--album-limit",
                "2",
            ]
        )
        == 0
    )
    assert creator.main(_creator_arguments(albums, output)) == 0
    captured = capsys.readouterr()
    assert yaml.safe_load(output.read_text("utf-8")) == {
        "views": [
            {
                "type": "sections",
                "sections": [
                    {
                        "type": "grid",
                        "column_span": 1,
                        "cards": [
                            {
                                "type": "picture",
                                "image": {
                                    "media_content_id": cover,
                                    "media_content_type": "",
                                    "metadata": {
                                        "navigateIds": [
                                            {},
                                            {
                                                "media_content_type": "",
                                                "media_content_id": (
                                                    "__MANUAL_ENTRY__"
                                                ),
                                            },
                                        ]
                                    },
                                },
                                "tap_action": {
                                    "action": "url",
                                    "url_path": "https://open.spotify.com/album/aaaaaaaaaaaaaaaaaaaaaa",
                                },
                                "grid_options": {"columns": 6, "rows": "auto"},
                                "alt_text": "Original Title: 084",
                            },
                            {
                                "type": "button",
                                "name": "  Unchanged Title  ",
                                "show_icon": False,
                                "show_name": True,
                                "tap_action": {
                                    "action": "url",
                                    "url_path": "https://open.spotify.com/album/dddddddddddddddddddddd",
                                },
                                "grid_options": {"columns": 6, "rows": "auto"},
                            },
                        ],
                    }
                ],
            }
        ],
    }
    assert captured.err == (
        "Warning: Album dddddddddddddddddddddd: "
        "no usable cover URL is in the JSON data. Cover policy: text.\n"
        "Omitted album bbbbbbbbbbbbbbbbbbbbbb: album is not available in DE.\n"
        "Omitted album cccccccccccccccccccccc: album is not available in DE.\n"
    )
    assert len(replay_http.calls) == 3
    assert all(
        "/tracks" not in str(call.request.url) for call in replay_http.calls
    )


@pytest.mark.parametrize("case_index", range(6))
@pytest.mark.parametrize(
    "level",
    ["TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"],
)
def test_error_fixtures_preserve_output_and_redact_logs(
    tmp_path: pathlib.Path,
    capsys,
    replay_http,
    case_index: int,
    level: str,
) -> None:
    case = _fixture("synthetic-errors")["cases"][case_index]
    token = _token_reply().json()
    token["description"] = f"Issued {_TOKEN}"
    token["nested"] = [{"refresh_token": _NESTED}]
    body = case["body"]
    body["access_token"] = _TOKEN
    body["diagnostic"] = {
        "Authorization": _NESTED,
        "message": f"echo {_TOKEN} {_CLIENT} {_SECRET} {_NESTED}",
    }
    error_response = httpx.Response(
        case["status"],
        json=body,
        headers=case.get("headers", {}),
    )
    replay_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=(
            error_response
            if case["endpoint"] == "token"
            else httpx.Response(200, json=token)
        )
    )
    if case["endpoint"] == "albums":
        responses = [error_response]
        if "after_retry" in case:
            responses.append(httpx.Response(200, json=case["after_retry"]))
        replay_http.get(_ENDPOINT).mock(side_effect=responses)
    albums = tmp_path / "albums.json"
    original = b'{"previous": "collection"}\n'
    albums.write_bytes(original)
    output = tmp_path / "artist.yaml"
    logs = tmp_path / "logs"
    expected_code = 0 if "after_retry" in case else 1
    assert (
        getter.main([*_arguments(albums, level), "-f", "--log-dir", str(logs)])
        == expected_code
    )
    if not expected_code:
        assert (
            creator.main(
                [
                    *_creator_arguments(albums, output, level),
                    "--log-dir",
                    str(logs),
                ]
            )
            == 0
        )
    captured = capsys.readouterr()
    log = next(logs.glob("spotify-getter-*.log"))
    diagnostic = log.read_text("utf-8")
    if expected_code:
        assert albums.read_bytes() == original
        assert not output.exists()
        assert len(replay_http.calls) == (
            1 if case["endpoint"] == "token" else 2
        )
        endpoint = (
            "POST accounts.spotify.com/api/token"
            if case["endpoint"] == "token"
            else f"GET api.spotify.com/v1/artists/{_ARTIST}/albums"
        )
        message = (
            f"Spotify authentication failed: {endpoint} "
            f"HTTP {case['status']}.\n"
            if case["status"] in {401, 403}
            else f"Spotify returned HTTP {case['status']}: {endpoint}.\n"
        )
        assert captured.err == message
    else:
        assert yaml.safe_load(output.read_text("utf-8")) == {
            "views": [
                {
                    "type": "sections",
                    "sections": [
                        {
                            "type": "grid",
                            "cards": [],
                            "column_span": 1,
                        }
                    ],
                }
            ],
        }
        assert captured.err == ""
        assert len(replay_http.calls) == 3
    published = [albums.read_text("utf-8")]
    if output.exists():
        published.append(output.read_text("utf-8"))
    for text in (captured.out, captured.err, diagnostic, *published):
        for secret in (_TOKEN, _CLIENT, _SECRET, _NESTED):
            assert secret not in text
    for text in (captured.out, diagnostic):
        assert ("Spotify response JSON:" in text) == (level == "TRACE")
        assert ("fixture-body-marker" in text) == (level == "TRACE")
        if level == "TRACE":
            assert '"Authorization": "[REDACTED]"' in text
            assert '"message": "echo [REDACTED]' in text
            if case["endpoint"] == "albums":
                assert '"access_token": "[REDACTED]"' in text
                assert '"token_type": "Bearer"' in text


def test_fixture_provenance_and_secret_placeholders() -> None:
    private = {
        "authorization",
        "clientid",
        "clientsecret",
        "accesstoken",
        "refreshtoken",
        "idtoken",
        "token",
        "secret",
        "password",
        "apikey",
        "cookie",
        "setcookie",
    }

    def check(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                normalized = "".join(c for c in key.lower() if c.isalnum())
                if normalized in private:
                    assert item == "[REDACTED]"
                check(item)
        elif isinstance(value, list):
            for item in value:
                check(item)
        elif isinstance(value, str):
            assert "SENTINEL-REPLAY-" not in value
            assert not value.startswith("Bearer ")

    paths = sorted(_FIXTURES.glob("*.json"))
    assert len(paths) == 5
    for path in paths:
        fixture = json.loads(path.read_text("utf-8"))
        provenance = fixture["provenance"]
        assert provenance["kind"] in {"captured", "synthetic"}
        assert path.stem.startswith(provenance["kind"] + "-")
        assert provenance["source"]
        assert provenance["date"] == "2026-11-06"
        assert provenance["notes"]
        check(fixture)
