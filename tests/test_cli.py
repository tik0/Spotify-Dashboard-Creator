"""Test CLI behavior with controlled HTTP responses and temporary files."""

import datetime
import pathlib
import re
import subprocess
import time

import httpx
import pytest
import respx
import yaml

from spotify_dashboards import collection, creator, dashboard, getter, spotify

ARTIST_ID = "0vLsqW05dyLvjuKKftAEGA"
ARTIST_URL = f"https://open.spotify.com/intl-de/artist/{ARTIST_ID}"
COVER_URL = "https://i.scdn.co/image/test-cover"
_REAL_MONOTONIC = time.monotonic
_REAL_SLEEP = time.sleep


def _run_tools(
    getter_arguments: list[str], creator_arguments: list[str]
) -> int:
    """Run the getter, then run the creator only if the getter succeeds."""
    exit_code = getter.main(getter_arguments)
    if exit_code:
        return exit_code
    return creator.main(creator_arguments)


def _write_collection(
    path: pathlib.Path,
    albums: list[dict[str, object]],
    *,
    market: str | None = None,
) -> pathlib.Path:
    """Write a valid collection JSON file for offline creator tests."""
    document = collection.build_collection(
        list(albums),
        artist_id=ARTIST_ID,
        market=market,
        page_size=50,
        collected_at=datetime.datetime(2026, 11, 10, tzinfo=datetime.UTC),
    )
    path.write_text(
        collection.serialize_collection(document),
        encoding="utf-8",
        newline="\n",
    )
    return path


class SpotifyClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.waits: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += seconds


@pytest.fixture(autouse=True)
def spotify_clock(monkeypatch) -> SpotifyClock:
    clock = SpotifyClock()
    monkeypatch.setattr(spotify, "_monotonic", lambda: clock.now)
    monkeypatch.setattr(spotify, "_sleep", clock.sleep)
    return clock


def test_fake_spotify_clock_leaves_shared_time_functions_unchanged() -> None:
    assert time.monotonic is _REAL_MONOTONIC
    assert time.sleep is _REAL_SLEEP


@pytest.mark.parametrize(
    ("delay_arguments", "delay"),
    [([], 0.01), (["--min-delay", "125"], 0.125)],
    ids=["default", "custom"],
)
def test_cli_delays_token_pages_and_repeated_retries(
    tmp_path: pathlib.Path,
    spotify_http,
    spotify_clock: SpotifyClock,
    delay_arguments: list[str],
    delay: float,
) -> None:
    attempts: list[tuple[str, float]] = []
    endpoint = f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"

    def token_reply(request: httpx.Request) -> httpx.Response:
        attempts.append(("token", spotify_clock.now))
        assert spotify_clock.waits[-1] == delay
        return httpx.Response(200, json={"access_token": "fixture-token"})

    def album_reply(request: httpx.Request) -> httpx.Response:
        attempts.append(("album", spotify_clock.now))
        assert spotify_clock.waits[-1] == delay
        count = len(attempts)
        if count in {2, 3}:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={})
        if count == 4:
            return httpx.Response(
                200,
                json={
                    "items": [_album()],
                    "total": 2,
                    "next": f"{endpoint}?offset=1&limit=1",
                },
            )
        return httpx.Response(
            200,
            json={
                "items": [_album(album_id="a" * 22)],
                "total": 2,
                "next": None,
            },
        )

    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        side_effect=token_reply
    )
    spotify_http.get(endpoint).mock(side_effect=album_reply)
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(tmp_path / "albums.json"),
                "--client-id",
                "fixture-client",
                "--client-secret",
                "fixture-secret",
                *delay_arguments,
            ]
        )
        == 0
    )
    assert [kind for kind, _ in attempts] == [
        "token",
        "album",
        "album",
        "album",
        "album",
    ]
    assert [now for _, now in attempts] == pytest.approx(
        [delay, 2 * delay, 1 + 3 * delay, 2 + 4 * delay, 2 + 5 * delay]
    )
    assert spotify_clock.waits == [delay, delay, 1, delay, 1, delay, delay]


@pytest.mark.parametrize("rate_limit", [1, 2, 6])
def test_cli_counts_failed_attempts_at_exact_rolling_boundary(
    tmp_path: pathlib.Path,
    spotify_http,
    spotify_clock: SpotifyClock,
    rate_limit: int,
) -> None:
    attempts: list[float] = []
    total_attempts = rate_limit * 2 + 1

    def reply(request: httpx.Request) -> httpx.Response:
        attempts.append(spotify_clock.now)
        if request.method == "POST":
            return httpx.Response(200, json={"access_token": "fixture-token"})
        if len(attempts) < total_attempts:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={})
        return httpx.Response(200, json={"items": [], "total": 0, "next": None})

    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        side_effect=reply
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(side_effect=reply)
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(tmp_path / "albums.json"),
                "--client-id",
                "fixture-client",
                "--client-secret",
                "fixture-secret",
                "--min-delay",
                "0",
                "--rate-limit",
                str(rate_limit),
            ]
        )
        == 0
    )
    assert attempts == [0] * rate_limit + [30] * rate_limit + [60]
    assert all(
        sum(now - 30 < attempt <= now for attempt in attempts) <= rate_limit
        for now in attempts
    )


@pytest.fixture
def spotify_http():
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


def _album(
    album_id: str = "11uIA0NksKWJ2xjjTMvO8x",
    title: str = "Sample Album",
    release_date: str = "2024-01-02",
    precision: str = "day",
    cover_url: str = COVER_URL,
    cover_urls: tuple[str, ...] | None = None,
    cover_sizes: tuple[tuple[int, int], ...] | None = None,
) -> dict[str, object]:
    urls = cover_urls or (cover_url,)
    sizes = cover_sizes or tuple((640, 640) for _ in urls)
    return {
        "id": album_id,
        "name": title,
        "album_type": "album",
        "release_date": release_date,
        "release_date_precision": precision,
        "total_tracks": 1,
        "artists": [{"id": ARTIST_ID, "name": "Sample Artist"}],
        "images": [
            {"url": url, "height": height, "width": width}
            for url, (width, height) in zip(urls, sizes, strict=True)
        ],
        "external_urls": {
            "spotify": f"https://open.spotify.com/album/{album_id}"
        },
    }


@pytest.mark.parametrize(
    ("arguments", "expected_cover"),
    [
        ([], "300"),
        (["--min-cover-width", "20", "--min-cover-height", "30"], "64"),
        (["--min-cover-width", "64", "--min-cover-height", "64"], "64"),
        (["--min-cover-width", "65", "--min-cover-height", "64"], "300"),
        (["--min-cover-width", "65"], "300"),
        (["--min-cover-width", "301"], "640"),
        (["--min-cover-width", "1000"], "640"),
    ],
)
def test_cli_selects_smallest_cover_meeting_dimensions_then_largest_fallback(
    tmp_path: pathlib.Path,
    spotify_http,
    arguments: list[str],
    expected_cover: str,
) -> None:
    covers = tuple(f"https://i.scdn.co/image/{size}" for size in (640, 300, 64))
    albums = _write_collection(
        tmp_path / "albums.json",
        [
            _album(
                cover_urls=covers,
                cover_sizes=((640, 640), (300, 300), (64, 64)),
            )
        ],
    )
    output = tmp_path / "artist.yaml"
    assert creator.main([str(albums), "--output", str(output), *arguments]) == 0
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards[0]["image"]["media_content_id"].endswith(expected_cover)
    assert not spotify_http.calls


def test_cli_selects_cover_without_fetching_image_data(
    tmp_path: pathlib.Path,
    spotify_http,
) -> None:
    covers = tuple(f"https://i.scdn.co/image/{size}" for size in (640, 300, 64))
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    _album(
                        cover_urls=covers,
                        cover_sizes=((640, 640), (300, 300), (64, 64)),
                    )
                ],
                "total": 1,
                "next": None,
            },
        )
    )

    albums = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    assert (
        _run_tools(
            [
                ARTIST_URL,
                "--output",
                str(albums),
                "--access-token",
                "fixture-token",
            ],
            [str(albums), "--output", str(output)],
        )
        == 0
    )
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards[0]["image"]["media_content_id"] == covers[1]
    assert not any(
        call.request.url.host == "i.scdn.co" for call in spotify_http.calls
    )


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--min-cover-width", "0"),
        ("--min-cover-width", "-1"),
        ("--min-cover-width", "1.5"),
        ("--min-cover-width", "invalid"),
        ("--min-cover-height", "0"),
        ("--min-cover-height", "-1"),
        ("--min-cover-height", "1.5"),
        ("--min-cover-height", "invalid"),
    ],
)
def test_creator_rejects_invalid_min_cover_dimensions(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    option: str,
    value: str,
) -> None:
    with pytest.raises(SystemExit) as error:
        creator.main(
            [
                str(tmp_path / "albums.json"),
                "--output",
                str(tmp_path / "artist.yaml"),
                option,
                value,
            ]
        )
    assert error.value.code == 2
    assert "positive integer in pixels" in capsys.readouterr().err
    assert len(spotify_http.calls) == 0


@pytest.mark.parametrize("value", ["-1", "1.5", "invalid"])
def test_cli_rejects_invalid_min_delay_before_http(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    value: str,
) -> None:
    output = tmp_path / "albums.json"
    with pytest.raises(SystemExit) as error:
        getter.main([ARTIST_URL, "--output", str(output), "--min-delay", value])
    assert error.value.code == 2
    assert "non-negative integer in milliseconds" in capsys.readouterr().err
    assert len(spotify_http.calls) == 0
    assert not output.exists()


@pytest.mark.parametrize("rate_limit", [1, 6])
def test_cli_market_uses_only_album_pages_with_delays_and_retries(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    spotify_clock: SpotifyClock,
    rate_limit: int,
) -> None:
    times: list[float] = []
    endpoint = f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    albums = [
        {**_album(album_id="a" * 22), "available_markets": ["DE"]},
        {**_album(album_id="b" * 22), "available_markets": ["US"]},
        {**_album(album_id="c" * 22), "restrictions": {"reason": "market"}},
        _album(album_id="d" * 22),
    ]
    responses = iter(
        [
            httpx.Response(
                429, headers={"Retry-After": "0"}, json={"error": "wait"}
            ),
            httpx.Response(
                200,
                json={
                    "items": albums[:2],
                    "total": 4,
                    "next": f"{endpoint}?offset=2&limit=2",
                },
            ),
            httpx.Response(
                200,
                json={
                    "items": albums[2:],
                    "total": 4,
                    "next": None,
                },
            ),
        ]
    )

    def token_reply(request: httpx.Request) -> httpx.Response:
        times.append(spotify_clock.now)
        assert spotify_clock.waits[-1] == 0.01
        return httpx.Response(200, json={"access_token": "fixture-token"})

    def album_reply(request: httpx.Request) -> httpx.Response:
        times.append(spotify_clock.now)
        assert request.url.params["market"] == "DE"
        return next(responses)

    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        side_effect=token_reply
    )
    spotify_http.get(endpoint).mock(side_effect=album_reply)
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    assert (
        _run_tools(
            [
                ARTIST_URL,
                "--output",
                str(albums_json),
                "--market",
                "de",
                "--album-limit",
                "2",
                "--rate-limit",
                str(rate_limit),
                "--verbose",
                "--client-id",
                "fixture-client",
                "--client-secret",
                "fixture-secret",
            ],
            [str(albums_json), "--output", str(output), "--verbose"],
        )
        == 0
    )
    assert len(times) == 4
    assert all(
        sum(now - 30 < time <= now for time in times) <= rate_limit
        for now in times
    )
    assert sum(wait == 0.01 for wait in spotify_clock.waits) == 4
    assert all(
        "/tracks" not in str(call.request.url) for call in spotify_http.calls
    )
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert [
        card["tap_action"]["url_path"].split("/")[-1] for card in cards
    ] == [
        "a" * 22,
        "d" * 22,
    ]
    assert "album is not available in DE" in capsys.readouterr().err


def test_cli_market_does_not_check_embedded_track_playability(
    tmp_path: pathlib.Path,
    spotify_http,
) -> None:
    album = {
        **_album(),
        "available_markets": ["DE"],
        "tracks": {"items": [{"is_playable": False}]},
    }
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"items": [album], "total": 1, "next": None},
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    assert (
        _run_tools(
            [
                ARTIST_URL,
                "--output",
                str(albums_json),
                "--market",
                "DE",
                "--access-token",
                "fixture-token",
            ],
            [str(albums_json), "--output", str(output)],
        )
        == 0
    )
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert len(cards) == 1
    assert all(
        "/tracks" not in str(call.request.url) for call in spotify_http.calls
    )


@pytest.mark.parametrize(
    ("retry_after", "expected_waits", "retry_time"),
    [
        ("5", [5, 25], 30),
        ("29", [29, 1], 30),
        ("30", [30], 30),
        ("40", [40], 40),
    ],
)
def test_cli_retry_obeys_both_retry_after_and_local_budget(
    tmp_path: pathlib.Path,
    spotify_http,
    spotify_clock: SpotifyClock,
    retry_after: str,
    expected_waits: list[int],
    retry_time: int,
) -> None:
    times: list[float] = []

    def respond(request: httpx.Request) -> httpx.Response:
        times.append(spotify_clock.now)
        if len(times) == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": retry_after},
                json={"error": {"message": "rate limited"}},
            )
        return httpx.Response(200, json={"items": [], "total": 0, "next": None})

    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(side_effect=respond)
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(tmp_path / "albums.json"),
                "--access-token",
                "fixture-token",
                "--rate-limit",
                "1",
                "--min-delay",
                "0",
            ]
        )
        == 0
    )
    assert times == [0, retry_time]
    assert [wait for wait in spotify_clock.waits if wait] == expected_waits


@pytest.mark.parametrize("value", ["0", "-1", "1.5", "invalid"])
def test_cli_rejects_invalid_request_rate_before_http(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    value: str,
) -> None:
    output = tmp_path / "albums.json"
    with pytest.raises(SystemExit) as error:
        getter.main(
            [ARTIST_URL, "--output", str(output), "--rate-limit", value]
        )
    assert error.value.code == 2
    assert "Rate limit must be a positive integer" in capsys.readouterr().err
    assert len(spotify_http.calls) == 0
    assert not output.exists()


@pytest.mark.parametrize(
    "retry_after", [None, "", "-1", "1.5", "invalid", "Wed, 21 Oct 2015"]
)
def test_cli_rate_limit_invalid_retry_after_fails_without_retry(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    spotify_clock: SpotifyClock,
    retry_after: str | None,
) -> None:
    listing = spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            429,
            json={"error": {"message": "rate limited"}},
            headers={} if retry_after is None else {"Retry-After": retry_after},
        )
    )
    output = _write_collection(tmp_path / "albums.json", [_album()])
    original = output.read_bytes()
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(output),
                "--access-token",
                "fixture-token",
                "-f",
            ]
        )
        == 1
    )
    assert "HTTP 429" in capsys.readouterr().err
    assert listing.call_count == 1
    assert spotify_clock.waits == [0.01]
    assert output.read_bytes() == original


def test_cli_creates_unfiltered_dashboard_from_spotify_catalogue(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    template = dashboard.template_path()
    original_template = template.read_bytes()
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "fixture-token",
                "token_type": "Bearer",
                "expires_in": 3600,
            },
        )
    )
    listing = spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [_album()],
                "next": None,
                "total": 1,
            },
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().out == ""
    document = yaml.safe_load(output.read_text(encoding="utf-8"))
    cards = document["views"][0]["sections"][0]["cards"]
    assert len(cards) == 1
    assert cards[0]["alt_text"] == "Sample Album"
    assert cards[0]["image"]["media_content_id"] == COVER_URL
    assert cards[0]["tap_action"]["url_path"] == (
        "https://open.spotify.com/album/11uIA0NksKWJ2xjjTMvO8x"
    )
    assert listing.calls.last.request.url.params["include_groups"] == "album"
    assert "market" not in listing.calls.last.request.url.params
    assert template.read_bytes() == original_template


@pytest.mark.parametrize(
    "artist_url",
    [
        "http://open.spotify.com/artist/0vLsqW05dyLvjuKKftAEGA",
        "https://example.com/artist/0vLsqW05dyLvjuKKftAEGA",
        "https://open.spotify.com/album/11uIA0NksKWJ2xjjTMvO8x",
        "https://open.spotify.com/playlist/11uIA0NksKWJ2xjjTMvO8x",
        "https://open.spotify.com/artist/not-a-spotify-id",
    ],
)
def test_cli_rejects_invalid_or_non_artist_urls(
    tmp_path: pathlib.Path, capsys, spotify_http, artist_url: str
) -> None:
    output = tmp_path / "albums.json"

    exit_code = getter.main(
        [
            artist_url,
            "--output",
            str(output),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "ARTIST_URL" in capsys.readouterr().err
    assert not output.exists()


def test_cli_requires_output_destination(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    with pytest.raises(SystemExit) as result:
        getter.main([ARTIST_URL])

    assert result.value.code == 2
    assert "--output" in capsys.readouterr().err
    with pytest.raises(SystemExit) as creator_result:
        creator.main([str(tmp_path / "albums.json")])

    assert creator_result.value.code == 2
    assert "--output" in capsys.readouterr().err


def test_cli_help_explains_tools_environment_and_defaults(
    capsys, spotify_http
) -> None:
    with pytest.raises(SystemExit) as result:
        getter.main(["--help"])

    getter_help = " ".join(capsys.readouterr().out.split())
    assert result.value.code == 0
    with pytest.raises(SystemExit) as creator_result:
        creator.main(["--help"])
    creator_help = " ".join(capsys.readouterr().out.split())
    assert creator_result.value.code == 0
    assert "Collect all albums" in getter_help
    assert "SPOTIFY_CLIENT_ID" in getter_help
    assert "--market" in getter_help
    assert "--album-limit" in getter_help
    assert "--template" not in getter_help
    assert "Home Assistant dashboard" in creator_help
    assert "--template" in creator_help
    assert "--sort {date,title}" in creator_help
    assert "--min-cover-width" in creator_help
    assert "offline" in creator_help
    assert "--market" not in creator_help
    assert "--log-dir" in creator_help
    assert "--verbose" in creator_help


def test_cli_version_exits_without_requests(capsys, spotify_http) -> None:
    with pytest.raises(SystemExit) as result:
        getter.main(["--version"])

    assert result.value.code == 0
    captured = capsys.readouterr()
    assert captured.out == "spotify-getter 0.2.0\n"
    with pytest.raises(SystemExit) as creator_result:
        creator.main(["--version"])
    assert creator_result.value.code == 0
    assert capsys.readouterr().out == "ha-dashboard-creator 0.2.0\n"
    assert capsys.readouterr().err == ""
    assert not spotify_http.calls


def test_readme_quickstart_lists_every_cli_argument(
    capsys, spotify_http
) -> None:
    getter_help = getter._parser().format_help()
    creator_help = creator._parser().format_help()
    readme = (pathlib.Path(__file__).parents[1] / "README.md").read_text(
        encoding="utf-8"
    )
    assert readme.splitlines()[2] == "## Quickstart"
    getter_table = readme.split("### Getter arguments", 1)[1].split(
        "\n### Creator arguments", 1
    )[0]
    creator_table = readme.split("### Creator arguments", 1)[1].split(
        "\nExplicit authentication", 1
    )[0]
    for help_text, table in (
        (getter_help, getter_table),
        (creator_help, creator_table),
    ):
        flags = set(re.findall(r"--[a-z][a-z-]*|-[hfr]\b", help_text))
        rows = [
            line.split("|")[1]
            for line in table.splitlines()
            if line.startswith("|")
        ]
        documented = set(re.findall(r"--[a-z][a-z-]*|-[hfr]\b", " ".join(rows)))
        assert flags == documented
    assert "ARTIST_URL" in getter_table
    assert "ALBUMS_JSON" in creator_table


def test_cli_supports_output_paths_with_spaces_and_unicode(
    tmp_path: pathlib.Path,
    spotify_http,
) -> None:
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"items": [], "total": 0, "next": None},
        )
    )
    output_directory = tmp_path / "Album output \u00e4"
    albums_json = output_directory / "Spotify albums \u00e4.json"
    output = output_directory / "Artist dashboard.yaml"
    assert (
        _run_tools(
            [
                ARTIST_URL,
                "--output",
                str(albums_json),
                "--access-token",
                "fixture-token",
            ],
            [str(albums_json), "--output", str(output)],
        )
        == 0
    )
    document = yaml.safe_load(output.read_text(encoding="utf-8"))
    assert document["views"][0]["sections"][0]["cards"] == []


def test_uv_installed_command_entry_point_smoke_check() -> None:
    for command, expected in (
        ("spotify-getter", "Collect all albums"),
        ("ha-dashboard-creator", "Create a Home Assistant dashboard"),
    ):
        result = subprocess.run(
            ["uv", "run", command, "--help"],
            cwd=pathlib.Path(__file__).parents[1],
            capture_output=True,
            check=False,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0
        assert expected in result.stdout


def test_cli_refuses_to_overwrite_the_default_template(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = dashboard.template_path()
    original = output.read_bytes()
    albums_json = _write_collection(tmp_path / "albums.json", [_album()])

    exit_code = creator.main([str(albums_json), "--output", str(output), "-f"])

    assert exit_code == 1
    assert "must not overwrite" in capsys.readouterr().err
    assert output.read_bytes() == original
    assert not spotify_http.calls


def test_cli_deduplicates_album_ids_and_sorts_by_release_date(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    listing = spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "items": [
                        _album(
                            title="Older Edition",
                            release_date="2020",
                            precision="year",
                        )
                    ],
                    "next": (
                        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
                        "?include_groups=album&limit=50&offset=50"
                    ),
                    "total": 3,
                },
            ),
            httpx.Response(
                200,
                json={
                    "items": [
                        _album(title="Duplicate ID"),
                        _album(
                            album_id="6FLO3ExDCl0GwkzjCQGq0x",
                            title="Newer Edition",
                            release_date="2025-03",
                            precision="month",
                        ),
                    ],
                    "next": None,
                    "total": 3,
                },
            ),
        ]
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert [card["alt_text"] for card in cards] == [
        "Newer Edition",
        "Older Edition",
    ]
    assert len(cards) == 2
    assert listing.call_count == 2


@pytest.mark.parametrize(
    ("sort_mode", "ordered_ids"),
    [
        ("date", ["0", "e", "d", "f", "b", "a", "c"]),
        ("title", ["e", "f", "a", "0", "d", "c", "b"]),
    ],
)
def test_cli_sort_descending_preserves_album_names_and_is_stable(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    sort_mode: str,
    ordered_ids: list[str],
) -> None:
    albums = [
        _album(
            album_id="b" * 22,
            title="084 - Tatort Skater-Park",
            release_date="2020-01-01",
        ),
        _album(
            album_id="a" * 22,
            title="Episode 1000: Die Zeit 10",
            release_date="2019-01-01",
        ),
        _album(
            album_id="c" * 22,
            title="1000 - Another edition",
            release_date="2018-01-01",
        ),
        _album(
            album_id="d" * 22,
            title="2024 - Year-end special",
            release_date="2024",
            precision="year",
        ),
        _album(
            album_id="e" * 22,
            title="Special 42 - Unnumbered",
            release_date="2025-02",
            precision="month",
        ),
        _album(
            album_id="0" * 22,
            title="Another Special",
            release_date="2025-02",
            precision="month",
        ),
        _album(
            album_id="f" * 22,
            title="Folge 12 – 3 Geschichten",
            release_date="2022-01-01",
        ),
    ]
    sources = [
        _write_collection(tmp_path / "first.json", albums),
        _write_collection(tmp_path / "second.json", list(reversed(albums))),
    ]
    outputs = [tmp_path / "first.yaml", tmp_path / "second.yaml"]

    for source, output in zip(sources, outputs, strict=True):
        assert (
            creator.main(
                [str(source), "--output", str(output), "--sort", sort_mode]
            )
            == 0
        )

    first = yaml.safe_load(outputs[0].read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    titles_by_id = {album["id"]: album["name"] for album in albums}
    assert [card["alt_text"] for card in first] == [
        titles_by_id[identifier * 22] for identifier in ordered_ids
    ]
    assert [card["tap_action"]["url_path"].split("/")[4] for card in first] == [
        identifier * 22 for identifier in ordered_ids
    ]
    assert outputs[0].read_bytes() == outputs[1].read_bytes()
    assert not spotify_http.calls
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("arguments", "ordered_ids"),
    [
        ([], ["a", "b", "c", "d"]),
        (["--sort", "date"], ["a", "b", "c", "d"]),
        (["--sort", "title"], ["d", "c", "a", "b"]),
    ],
)
def test_cli_sort_preserves_spacing_and_breaks_equal_titles_by_id(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    arguments: list[str],
    ordered_ids: list[str],
) -> None:
    names = {
        "a": " Folge 7:  Original  ",
        "b": " Folge 7:  Original  ",
        "c": "Zeta",
        "d": "alpha",
    }
    albums = [
        _album(album_id=key * 22, title=names[key]) for key in reversed(names)
    ]
    albums_json = _write_collection(tmp_path / "albums.json", albums)
    output = tmp_path / "artist.yaml"
    assert (
        creator.main(
            [
                str(albums_json),
                "--output",
                str(output),
                "--verbose",
                *arguments,
            ]
        )
        == 0
    )
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert [card["alt_text"] for card in cards] == [
        names[key] for key in ordered_ids
    ]
    assert [
        card["tap_action"]["url_path"].split("/")[-1] for card in cards
    ] == [key * 22 for key in ordered_ids]
    captured = capsys.readouterr()
    assert "Folge 7:  Original" in captured.out
    assert "007 - Original" not in captured.out
    assert captured.err == ""
    assert not spotify_http.calls


def test_cli_uses_custom_template_album_card_and_preserves_non_album_content(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    template = tmp_path / "custom-template.yaml"
    document = yaml.safe_load(
        dashboard.template_path().read_text(encoding="utf-8")
    )
    section = document["views"][0]["sections"][0]
    section["column_span"] = 2
    blueprint = section["cards"][0]
    blueprint["grid_options"] = {"columns": 4, "rows": 8}
    blueprint["tap_action"]["confirmation"] = {"text": "Open album"}
    blueprint["image"]["metadata"]["custom_setting"] = "preserved"
    section["cards"].append(
        {
            "type": "picture",
            "image": {"media_content_id": "/local/non-album.png"},
            "tap_action": {"action": "none"},
            "alt_text": "Keep this non-album card",
        }
    )
    template.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    original_template = template.read_bytes()
    albums_json = _write_collection(tmp_path / "albums.json", [_album()])
    output = tmp_path / "generated.yaml"

    exit_code = creator.main(
        [
            str(albums_json),
            "--output",
            str(output),
            "--template",
            str(template),
        ]
    )

    assert exit_code == 0
    rendered = yaml.safe_load(output.read_text(encoding="utf-8"))
    rendered_section = rendered["views"][0]["sections"][0]
    assert rendered_section["column_span"] == 2
    assert rendered_section["cards"][0]["grid_options"] == {
        "columns": 4,
        "rows": 8,
    }
    assert rendered_section["cards"][0]["tap_action"]["confirmation"] == {
        "text": "Open album"
    }
    assert rendered_section["cards"][0]["image"]["metadata"][
        "custom_setting"
    ] == ("preserved")
    assert (
        rendered_section["cards"][1]["alt_text"] == "Keep this non-album card"
    )
    assert template.read_bytes() == original_template
    assert output != template
    assert capsys.readouterr().err == ""


def test_cli_custom_template_collision_is_rejected_without_changing_template(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    template = tmp_path / "custom-template.yaml"
    template.write_bytes(dashboard.template_path().read_bytes())
    original_template = template.read_bytes()
    albums_json = _write_collection(tmp_path / "albums.json", [_album()])

    exit_code = creator.main(
        [
            str(albums_json),
            "--output",
            str(template),
            "--template",
            str(template),
            "-f",
        ]
    )

    assert exit_code == 1
    assert "must not overwrite" in capsys.readouterr().err
    assert template.read_bytes() == original_template
    assert not spotify_http.calls


@pytest.mark.parametrize(
    "template_content", ["not: [valid", "unsupported: true"]
)
def test_cli_rejects_malformed_or_unsupported_custom_templates(
    tmp_path: pathlib.Path, capsys, spotify_http, template_content: str
) -> None:
    template = tmp_path / "invalid-template.yaml"
    template.write_text(template_content, encoding="utf-8")
    albums_json = _write_collection(tmp_path / "albums.json", [_album()])
    output = tmp_path / "artist.yaml"

    exit_code = creator.main(
        [
            str(albums_json),
            "--output",
            str(output),
            "--template",
            str(template),
        ]
    )

    assert exit_code == 1
    assert "template" in capsys.readouterr().err.lower()
    assert not output.exists()
    assert not spotify_http.calls


def test_cli_empty_catalogue_removes_template_album_cards_but_keeps_other_cards(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    template = tmp_path / "custom-template.yaml"
    document = yaml.safe_load(
        dashboard.template_path().read_text(encoding="utf-8")
    )
    document["views"][0]["sections"][0]["cards"].append(
        {"type": "button", "name": "Keep me"}
    )
    template.write_text(
        yaml.safe_dump(document, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    albums_json = _write_collection(tmp_path / "albums.json", [])
    output = tmp_path / "artist.yaml"

    exit_code = creator.main(
        [
            str(albums_json),
            "--output",
            str(output),
            "--template",
            str(template),
        ]
    )

    assert exit_code == 0
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards == [{"type": "button", "name": "Keep me"}]
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("verbose", "save_report"),
    [(False, False), (True, False), (False, True), (True, True)],
)
@pytest.mark.parametrize("level", ["INFO", "CRITICAL"])
def test_cli_logging_options_control_stdout_and_tool_logs_independently(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    verbose: bool,
    save_report: bool,
    level: str,
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [_album()], "next": None, "total": 1}
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    report_dir = tmp_path / "reports"
    shared = ["--log-level", level]
    if verbose:
        shared.append("--verbose")
    if save_report:
        shared.extend(["--log-dir", str(report_dir)])

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            *shared,
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output), *shared],
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert bool(captured.out) is verbose
    assert captured.err == ""
    assert list(report_dir.glob("*.md")) == []
    reports = list(report_dir.glob("*.log")) if save_report else []
    assert len(reports) == 2 * int(save_report)
    if verbose:
        assert "RUN SUMMARY" in captured.out
        assert "Albums written: 1" in captured.out
    if save_report:
        getter_log = next(
            path for path in reports if "spotify-getter" in path.name
        )
        creator_log = next(
            path for path in reports if "ha-dashboard-creator" in path.name
        )
        report = creator_log.read_text(encoding="utf-8")
        assert "RUN SUMMARY\n===========" in report
        assert "Sample Artist" not in report
        assert "Spotify artist ID" in report
        getter_text = getter_log.read_text(encoding="utf-8")
        assert ("Spotify response:" in getter_text) == (level == "INFO")
        if verbose:
            assert report in captured.out


@pytest.mark.parametrize(
    "level",
    ["TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"],
)
def test_cli_diagnostic_levels_identify_failed_request_without_secrets(
    tmp_path: pathlib.Path, capsys, spotify_http, level: str
) -> None:
    secret = "sentinel-diagnostic-secret"
    token = "sentinel-diagnostic-token"
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": token,
                "token_type": "Bearer",
                "nested": [{"refresh_token": "sentinel-refresh-token"}],
                "description": f"issued {token}",
            },
        )
    )
    endpoint = f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    spotify_http.get(endpoint).mock(
        return_value=httpx.Response(
            400,
            json={
                "error": {
                    "status": 400,
                    "message": (
                        f"Invalid limit; private {secret} {token} "
                        "fixture-client"
                    ),
                    "nested": [{"Authorization": "sentinel-header"}],
                }
            },
        )
    )
    report_dir = tmp_path / "logs"
    output = tmp_path / "albums.json"

    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(output),
                "--market",
                "de",
                "--client-id",
                "fixture-client",
                "--client-secret",
                secret,
                "--verbose",
                "--log-dir",
                str(report_dir),
                "--log-level",
                level.lower(),
            ]
        )
        == 1
    )

    captured = capsys.readouterr()
    diagnostic = next(report_dir.glob("*.log")).read_text(encoding="utf-8")
    assert list(report_dir.glob("*.md")) == []
    for text in (captured.out, captured.err, diagnostic):
        assert secret not in text
        assert token not in text
        assert "sentinel-refresh-token" not in text
        assert "sentinel-header" not in text
        assert "fixture-client" not in text
        assert '"Authorization": "sentinel-header"' not in text
        assert "HTTP 400" in text
        assert f"GET api.spotify.com/v1/artists/{ARTIST_ID}/albums" in text
    assert "CRITICAL" in diagnostic
    assert ("DEBUG" in diagnostic) == (level in {"TRACE", "DEBUG"})
    assert ("Spotify response:" in diagnostic) == (
        level in {"TRACE", "DEBUG", "INFO"}
    )
    assert ("Spotify response JSON:" in diagnostic) == (level == "TRACE")
    assert ("Invalid limit" in diagnostic) == (level == "TRACE")
    if level == "TRACE":
        assert '"status": 400' in diagnostic
        assert '"token_type": "Bearer"' in diagnostic
        assert '"access_token": "[REDACTED]"' in diagnostic
        assert '"Authorization": "[REDACTED]"' in diagnostic
        assert "[REDACTED]" in diagnostic
    if level in {"TRACE", "DEBUG"}:
        assert "'market': 'DE'" in diagnostic
        assert "'limit': '50'" in diagnostic
    assert not output.exists()


def test_cli_trace_records_album_validation_and_success(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [_album()], "next": None, "total": 1}
        )
    )
    albums_json = tmp_path / "albums.json"
    trace = ["--verbose", "--log-level", "TRACE"]
    assert (
        _run_tools(
            [
                ARTIST_URL,
                "--output",
                str(albums_json),
                "--access-token",
                "fixture-token",
                *trace,
            ],
            [
                str(albums_json),
                "--output",
                str(tmp_path / "artist.yaml"),
                *trace,
            ],
        )
        == 0
    )
    text = capsys.readouterr().out
    assert "TRACE" in text and "Selecting cover from collection" in text
    assert "SUCCESS" in text and "Dashboard published:" in text
    assert "fixture-token" not in text
    assert "Spotify response JSON:" in text
    assert '"total": 1' in text
    assert '"items": [' in text


@pytest.mark.parametrize("status", [400, 401, 403, 500])
def test_cli_trace_logs_token_endpoint_error_json(
    tmp_path: pathlib.Path, capsys, spotify_http, status: int
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            status,
            json={
                "error": "invalid_client",
                "error_description": "Client rejected fixture-secret",
            },
        )
    )
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(tmp_path / "albums.json"),
                "--client-id",
                "fixture-client",
                "--client-secret",
                "fixture-secret",
                "--verbose",
                "--log-level",
                "TRACE",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert (
        "Spotify response JSON: POST accounts.spotify.com/api/token"
        in captured.out
    )
    assert '"error": "invalid_client"' in captured.out
    assert "Client rejected [REDACTED]" in captured.out
    assert "fixture-secret" not in captured.out + captured.err
    assert f"HTTP {status}" in captured.err
    assert not (tmp_path / "albums.json").exists()


@pytest.mark.parametrize("status", [200, 400])
def test_cli_trace_handles_non_json_response_without_logging_raw_body(
    tmp_path: pathlib.Path, capsys, spotify_http, status: int
) -> None:
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            status, text="private fixture-token non-JSON"
        )
    )
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(tmp_path / "albums.json"),
                "--access-token",
                "fixture-token",
                "--verbose",
                "--log-level",
                "TRACE",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert "response body is not valid JSON; omitted" in captured.out
    assert "private" not in captured.out + captured.err
    assert "fixture-token" not in captured.out + captured.err
    assert ("invalid response" if status == 200 else "HTTP 400") in captured.err


def test_cli_log_level_alone_preserves_quiet_mode(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [], "next": None, "total": 0}
        )
    )
    albums_json = tmp_path / "albums.json"
    assert (
        _run_tools(
            [
                ARTIST_URL,
                "--output",
                str(albums_json),
                "--access-token",
                "fixture-token",
                "--log-level",
                "TRACE",
            ],
            [
                str(albums_json),
                "--output",
                str(tmp_path / "artist.yaml"),
                "--log-level",
                "TRACE",
            ],
        )
        == 0
    )
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
    assert list(tmp_path.glob("*.log")) == []


def test_cli_report_lists_written_albums_without_comparing_previous_output(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = tmp_path / "artist.yaml"
    output.write_bytes(dashboard.template_path().read_bytes())
    updated_cover = "https://i.scdn.co/image/updated-cover"
    stable_cover = (
        "https://i.scdn.co/image/ab67616d0000e1a32f37fcdfbd92c11358bf459f"
    )
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    _album(title="Updated title", cover_url=updated_cover),
                    _album(
                        album_id="2HPtwODz0Pe0MQtAAdJVd8",
                        title="100 - 100 Stunden",
                        release_date="2020-01-01",
                        cover_url=stable_cover,
                    ),
                    {
                        **_album(
                            album_id="6FLO3ExDCl0GwkzjCQGq0x",
                            title="No longer usable",
                        ),
                        "images": [],
                    },
                    _album(album_id="a" * 22, title="New | Album\nName"),
                ],
                "next": None,
                "total": 4,
            },
        )
    )
    albums_json = tmp_path / "albums.json"
    report_dir = tmp_path / "reports"
    logging_arguments = ["--verbose", "--log-dir", str(report_dir)]

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            *logging_arguments,
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output), "-f", *logging_arguments],
    )

    captured = capsys.readouterr()
    report_path = next(
        path
        for path in report_dir.glob("*.log")
        if "ha-dashboard-creator" in path.name
    )
    report = report_path.read_text(encoding="utf-8")
    assert exit_code == 0
    assert "Albums written: 4" in report
    assert "Written albums" in report and "New | Album Name" in report
    assert "no usable cover URL is in the JSON data" in report
    assert "100 - 100 Stunden" in report
    assert "Omitted albums" in report
    assert "RUN SUMMARY\n===========" in report
    assert "##" not in report and "**" not in report
    assert captured.out.endswith(report)
    assert "no usable cover URL is in the JSON data" in captured.err


def test_cli_collection_failure_does_not_publish_dashboard_or_summary(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(return_value=httpx.Response(503))
    report_dir = tmp_path / "reports"
    logging_arguments = ["--verbose", "--log-dir", str(report_dir)]

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            *logging_arguments,
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output), *logging_arguments],
    )

    captured = capsys.readouterr()
    reports = list(report_dir.glob("*.log"))
    assert len(reports) == 1
    assert "spotify-getter" in reports[0].name
    report = reports[0].read_text(encoding="utf-8")
    assert exit_code == 1
    assert "HTTP 503" in captured.err
    assert "Collection aborted" in report
    assert "RUN SUMMARY" not in report
    assert not albums_json.exists()
    assert not output.exists()


@pytest.mark.parametrize("tool", ["getter", "creator"])
def test_cli_rejects_unwritable_diagnostic_destination_before_publication(
    tmp_path: pathlib.Path, capsys, spotify_http, tool: str
) -> None:
    albums_json = _write_collection(tmp_path / "albums.json", [_album()])
    output = tmp_path / "artist.yaml"
    output.write_bytes(dashboard.template_path().read_bytes())
    target = albums_json if tool == "getter" else output
    original = target.read_bytes()
    report_path = tmp_path / "not-a-directory"
    report_path.write_text("block reports", encoding="utf-8")
    logging_arguments = ["--verbose", "--log-dir", str(report_path), "-f"]

    if tool == "getter":
        exit_code = getter.main(
            [
                ARTIST_URL,
                "--output",
                str(albums_json),
                *logging_arguments,
                "--client-id",
                "fixture-client",
                "--client-secret",
                "fixture-secret",
            ]
        )
    else:
        exit_code = creator.main(
            [str(albums_json), "--output", str(output), *logging_arguments]
        )

    captured = capsys.readouterr()
    assert exit_code == 1
    assert (
        "Could not open the diagnostic log; no output was published"
        in captured.err
    )
    assert captured.out == ""
    assert target.read_bytes() == original
    assert not spotify_http.calls


def test_cli_expired_supplied_token_preserves_existing_collection(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = _write_collection(tmp_path / "albums.json", [_album()])
    original = output.read_bytes()
    rejected = "expired-app-token"
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(return_value=httpx.Response(401, text=f"rejected {rejected}"))

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "-f",
            "--access-token",
            rejected,
        ]
    )

    error = capsys.readouterr().err
    assert exit_code == 1
    assert "authentication failed" in error.lower()
    assert rejected not in error
    assert output.read_bytes() == original


def test_cli_leaves_output_absent_when_a_later_catalogue_page_fails(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "items": [_album()],
                    "next": (
                        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
                        "?include_groups=album&limit=50&offset=50"
                    ),
                    "total": 2,
                },
            ),
            httpx.Response(503),
        ]
    )
    output = tmp_path / "albums.json"

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "HTTP 503" in capsys.readouterr().err
    assert not output.exists()


def test_cli_does_not_check_image_contents_or_download_covers(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [_album()], "next": None, "total": 1}
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards[0]["type"] == "picture"
    assert cards[0]["image"]["media_content_id"] == COVER_URL
    assert not any(
        call.request.url.host == "i.scdn.co" for call in spotify_http.calls
    )


def test_cli_does_not_create_output_or_expose_secrets_on_authentication_failure(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    secret = "sentinel-client-secret"
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(401, text=f"invalid secret {secret}")
    )
    output = tmp_path / "albums.json"

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "--client-id",
            "fixture-client",
            "--client-secret",
            secret,
        ]
    )

    assert exit_code == 1
    error = capsys.readouterr().err
    assert "authentication failed" in error
    assert secret not in error
    assert not output.exists()


def test_cli_creates_empty_dashboard_for_a_complete_empty_catalogue(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [], "next": None, "total": 0}
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards == []


def test_cli_forced_rerun_writes_current_catalogue(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        side_effect=[
            httpx.Response(
                200,
                json={"access_token": "fixture-token", "token_type": "Bearer"},
            ),
            httpx.Response(
                200,
                json={"access_token": "fixture-token", "token_type": "Bearer"},
            ),
        ]
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "items": [
                        _album(title="Old title"),
                        _album(
                            album_id="6FLO3ExDCl0GwkzjCQGq0x",
                            title="Removed album",
                            cover_url="https://i.scdn.co/image/removed",
                        ),
                    ],
                    "next": None,
                    "total": 2,
                },
            ),
            httpx.Response(
                200,
                json={
                    "items": [
                        _album(title="Updated title"),
                        _album(
                            album_id="2HPtwODz0Pe0MQtAAdJVd8",
                            title="Added album",
                            cover_url="https://i.scdn.co/image/added",
                        ),
                    ],
                    "next": None,
                    "total": 2,
                },
            ),
        ]
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    getter_arguments = [
        ARTIST_URL,
        "--output",
        str(albums_json),
        "--client-id",
        "fixture-client",
        "--client-secret",
        "fixture-secret",
    ]
    creator_arguments = [str(albums_json), "--output", str(output)]

    assert _run_tools(getter_arguments, creator_arguments) == 0
    first_output = output.read_bytes()

    rerun_exit_code = _run_tools(
        [*getter_arguments, "-f"], [*creator_arguments, "-f"]
    )

    assert rerun_exit_code == 0
    assert output.read_bytes() != first_output
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert [card["alt_text"] for card in cards] == [
        "Updated title",
        "Added album",
    ]
    assert capsys.readouterr().out == ""


def test_cli_preserves_existing_collection_when_forced_collection_fails(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = _write_collection(tmp_path / "albums.json", [_album()])
    original = output.read_bytes()
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(return_value=httpx.Response(503))

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "-f",
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "HTTP 503" in capsys.readouterr().err
    assert output.read_bytes() == original


def test_cli_preserves_existing_collection_when_a_later_page_fails(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = _write_collection(tmp_path / "albums.json", [_album()])
    original = output.read_bytes()
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        side_effect=[
            httpx.Response(
                200,
                json={
                    "items": [_album()],
                    "next": (
                        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
                        "?include_groups=album&limit=50&offset=50"
                    ),
                    "total": 2,
                },
            ),
            httpx.Response(503),
        ]
    )

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "-f",
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "HTTP 503" in capsys.readouterr().err
    assert output.read_bytes() == original


def test_cli_preserves_existing_collection_on_authentication_failure(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = _write_collection(tmp_path / "albums.json", [_album()])
    original = output.read_bytes()
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(return_value=httpx.Response(401, text="token rejected"))

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "-f",
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "authentication failed" in capsys.readouterr().err
    assert output.read_bytes() == original


def test_cli_creates_dashboard_with_supplied_app_only_access_token(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [_album()], "next": None, "total": 1}
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--access-token",
            "fixture-app-token",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert len(cards) == 1


def test_cli_uses_access_token_environment_variable(
    tmp_path: pathlib.Path, capsys, spotify_http, monkeypatch
) -> None:
    monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
    monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    monkeypatch.setenv("SPOTIFY_ACCESS_TOKEN", "fixture-environment-token")
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [], "next": None, "total": 0}
        )
    )
    output = tmp_path / "albums.json"

    exit_code = getter.main([ARTIST_URL, "--output", str(output)])

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    assert output.exists()


def test_cli_uses_developer_credentials_from_environment(
    tmp_path: pathlib.Path, capsys, spotify_http, monkeypatch
) -> None:
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "fixture-environment-client")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "fixture-environment-secret")
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [], "next": None, "total": 0}
        )
    )
    output = tmp_path / "albums.json"

    exit_code = getter.main([ARTIST_URL, "--output", str(output)])

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    assert output.exists()


@pytest.mark.parametrize(
    "arguments",
    [
        [
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
            "--access-token",
            "fixture-token",
        ],
        ["--client-id", "fixture-client"],
    ],
)
def test_cli_rejects_conflicting_or_incomplete_explicit_authentication(
    tmp_path: pathlib.Path, capsys, spotify_http, arguments: list[str]
) -> None:
    output = tmp_path / "albums.json"

    exit_code = getter.main([ARTIST_URL, "--output", str(output), *arguments])

    assert exit_code == 1
    assert "authentication" in capsys.readouterr().err
    assert not output.exists()


def test_cli_rejects_mixed_authentication_environment_modes(
    tmp_path: pathlib.Path, capsys, spotify_http, monkeypatch
) -> None:
    monkeypatch.setenv("SPOTIFY_ACCESS_TOKEN", "fixture-environment-token")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "fixture-client")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "fixture-secret")
    output = tmp_path / "albums.json"

    exit_code = getter.main([ARTIST_URL, "--output", str(output)])

    assert exit_code == 1
    assert "both authentication modes" in capsys.readouterr().err.lower()
    assert not output.exists()


def test_cli_does_not_fall_back_when_supplied_token_is_rejected(
    tmp_path: pathlib.Path, capsys, spotify_http, monkeypatch
) -> None:
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "fallback-client")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "fallback-secret")
    rejected = "sentinel-rejected-token"
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(return_value=httpx.Response(401, text=f"invalid token {rejected}"))
    output = tmp_path / "albums.json"

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "--access-token",
            rejected,
        ]
    )

    assert exit_code == 1
    error = capsys.readouterr().err
    assert "authentication failed" in error
    assert rejected not in error
    assert not output.exists()


@pytest.mark.parametrize("value", ["0", "-1", "51", "1.5", "invalid"])
def test_cli_rejects_invalid_page_limits_before_requests(
    tmp_path: pathlib.Path, capsys, spotify_http, value: str
) -> None:
    output = tmp_path / "albums.json"
    with pytest.raises(SystemExit) as error:
        getter.main(
            [ARTIST_URL, "--output", str(output), "--album-limit", value]
        )
    assert error.value.code == 2
    assert "integer from 1 to 50" in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize("market", ["Zz", "USA", "1D", ""])
def test_cli_rejects_invalid_market_codes(
    tmp_path: pathlib.Path, capsys, spotify_http, market: str
) -> None:
    output = tmp_path / "albums.json"

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "--market",
            market,
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "market" in capsys.readouterr().err.lower()
    assert not output.exists()


def test_getter_rejects_existing_output_before_authentication(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    output = tmp_path / "artist.yaml"
    original = b"not a Home Assistant dashboard"
    output.write_bytes(original)

    exit_code = getter.main(
        [
            ARTIST_URL,
            "--output",
            str(output),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ]
    )

    assert exit_code == 1
    assert "Output file already exists" in capsys.readouterr().err
    assert output.read_bytes() == original


@pytest.mark.parametrize(
    "body",
    [
        [],
        {"items": {}, "total": 0, "next": None},
        {"items": [], "total": True, "next": None},
        {"items": [], "total": 0, "next": {}},
    ],
)
def test_cli_rejects_invalid_album_response_shapes_and_preserves_output(
    tmp_path: pathlib.Path, capsys, spotify_http, body: object
) -> None:
    output = _write_collection(tmp_path / "albums.json", [_album()])
    original = output.read_bytes()
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(return_value=httpx.Response(200, json=body))
    assert (
        getter.main(
            [
                ARTIST_URL,
                "--output",
                str(output),
                "-f",
                "--access-token",
                "fixture-token",
            ]
        )
        == 1
    )
    assert "Spotify returned an" in capsys.readouterr().err
    assert output.read_bytes() == original


@pytest.mark.parametrize(
    "content",
    [
        "views: {}\n",
        "views: [null]\n",
        "views: [{sections: {}}]\n",
        "views: [{sections: [{cards: {}}]}]\n",
    ],
)
def test_cli_rejects_invalid_template_shapes_and_preserves_output(
    tmp_path: pathlib.Path, capsys, spotify_http, content: str
) -> None:
    template = tmp_path / "invalid-template.yaml"
    template.write_text(content, encoding="utf-8", newline="\n")
    albums_json = _write_collection(tmp_path / "albums.json", [_album()])
    output = tmp_path / "artist.yaml"
    original = dashboard.template_path().read_bytes()
    output.write_bytes(original)
    assert (
        creator.main(
            [
                str(albums_json),
                "--output",
                str(output),
                "-f",
                "--template",
                str(template),
            ]
        )
        == 1
    )
    assert "unsupported structure" in capsys.readouterr().err
    assert len(spotify_http.calls) == 0
    assert output.read_bytes() == original
    assert template.read_text("utf-8") == content


def test_cli_uses_first_equal_sized_cover_from_collection(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    alternate_cover = "https://i.scdn.co/image/test-alternate-cover"
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [_album(cover_urls=(COVER_URL, alternate_cover))],
                "next": None,
                "total": 1,
            },
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards[0]["image"]["media_content_id"] == COVER_URL
    assert not any(
        call.request.url.host == "i.scdn.co" for call in spotify_http.calls
    )


def test_cli_does_not_check_remote_cover_availability(
    tmp_path: pathlib.Path, capsys, spotify_http
) -> None:
    spotify_http.post("https://accounts.spotify.com/api/token").mock(
        return_value=httpx.Response(
            200,
            json={"access_token": "fixture-token", "token_type": "Bearer"},
        )
    )
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        return_value=httpx.Response(
            200, json={"items": [_album()], "next": None, "total": 1}
        )
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"

    exit_code = _run_tools(
        [
            ARTIST_URL,
            "--output",
            str(albums_json),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        [str(albums_json), "--output", str(output)],
    )

    assert exit_code == 0
    assert capsys.readouterr().err == ""
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert len(cards) == 1
    assert cards[0]["type"] == "picture"
    assert cards[0]["image"]["media_content_id"] == COVER_URL
    assert not any(
        call.request.url.host == "i.scdn.co" for call in spotify_http.calls
    )


@pytest.mark.parametrize("policy", ["skip", "text", "error"])
@pytest.mark.parametrize("problem", ["missing", "invalid-url"])
@pytest.mark.parametrize("existing", [False, True])
def test_cli_missing_cover_policy(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
    policy: str,
    problem: str,
    existing: bool,
) -> None:
    album = _album(title=" Folge 7: Original ")
    if problem == "missing":
        album["images"] = []
    elif problem == "invalid-url":
        album["images"] = [{"url": "http://invalid.example/cover"}]
    albums_json = _write_collection(tmp_path / "albums.json", [album])
    output = tmp_path / "artist.yaml"
    if existing:
        output.write_bytes(dashboard.template_path().read_bytes())
    original = output.read_bytes() if existing else None
    code = creator.main(
        [
            str(albums_json),
            "--output",
            str(output),
            *(["-f"] if existing else []),
            "--if-missing-cover",
            policy,
            "--verbose",
        ]
    )
    captured = capsys.readouterr()
    assert not spotify_http.calls
    assert "private transport details" not in captured.out + captured.err
    if policy == "error":
        assert code == 1
        assert "CRITICAL" in captured.out
        assert "Cover policy: error" in captured.err
        assert (output.read_bytes() if output.exists() else None) == original
        return
    assert code == 0
    assert "WARNING" in captured.out
    assert "Warning: Album" in captured.err
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    if policy == "skip":
        assert cards == []
        assert "Omitted: 1" in captured.out
    else:
        assert len(cards) == 1
        assert cards[0]["type"] == "button"
        assert cards[0]["name"] == album["name"]
        assert cards[0]["show_icon"] is False
        assert "image" not in cards[0]
        assert (
            cards[0]["tap_action"]["url_path"]
            == album["external_urls"]["spotify"]
        )
        assert "Omitted: 0" in captured.out


def test_cli_forced_reruns_write_text_cards_and_covers_from_current_data(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
) -> None:
    album = _album(title="Original name")
    without_cover = {**album, "images": []}
    spotify_http.get(
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    ).mock(
        side_effect=[
            httpx.Response(
                200, json={"items": [item], "total": 1, "next": None}
            )
            for item in (without_cover, without_cover, album, without_cover)
        ]
    )
    albums_json = tmp_path / "albums.json"
    output = tmp_path / "artist.yaml"
    getter_arguments = [
        ARTIST_URL,
        "--output",
        str(albums_json),
        "--access-token",
        "fixture-token",
        "--verbose",
    ]
    creator_arguments = [str(albums_json), "--output", str(output), "--verbose"]
    assert _run_tools(getter_arguments, creator_arguments) == 0
    assert "Albums written: 1" in capsys.readouterr().out
    getter_arguments.append("-f")
    creator_arguments.append("-f")
    assert _run_tools(getter_arguments, creator_arguments) == 0
    second = capsys.readouterr().out
    assert "Albums written: 1" in second
    assert _run_tools(getter_arguments, creator_arguments) == 0
    third = capsys.readouterr().out
    assert "Albums written: 1" in third
    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards[0]["type"] == "picture"
    assert (
        _run_tools(
            getter_arguments,
            [*creator_arguments, "--if-missing-cover", "skip"],
        )
        == 0
    )
    fourth = capsys.readouterr().out
    assert "Albums written: 0" in fourth


def test_cli_rejects_invalid_missing_cover_policy(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
) -> None:
    with pytest.raises(SystemExit) as error:
        creator.main(
            [
                str(tmp_path / "albums.json"),
                "--output",
                str(tmp_path / "artist.yaml"),
                "--if-missing-cover",
                "invalid",
            ]
        )
    assert error.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
    assert len(spotify_http.calls) == 0


def test_cli_cover_error_does_not_publish_earlier_valid_albums(
    tmp_path: pathlib.Path,
    capsys,
    spotify_http,
) -> None:
    albums_json = _write_collection(
        tmp_path / "albums.json",
        [
            _album(album_id="a" * 22),
            {**_album(album_id="b" * 22), "images": []},
        ],
    )
    output = tmp_path / "artist.yaml"
    assert (
        creator.main(
            [
                str(albums_json),
                "--output",
                str(output),
                "--if-missing-cover",
                "error",
                "--verbose",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert "CRITICAL" in captured.out
    assert "Cover policy: error" in captured.err
    assert not output.exists()
    assert not spotify_http.calls
