"""Test the versioned JSON interface shared by the two command-line tools."""

import datetime
import json
import pathlib

import httpx
import jsonschema
import pytest
import respx
import yaml

from spotify_dashboards import collection, creator, getter

ARTIST_ID = "0vLsqW05dyLvjuKKftAEGA"
ARTIST_URL = f"https://open.spotify.com/artist/{ARTIST_ID}"
ALBUM_ID = "11uIA0NksKWJ2xjjTMvO8x"


@pytest.mark.parametrize(
    ("sort_arguments", "descending", "ascending"),
    [
        ([], ["d", "b", "c", "a"], ["a", "b", "c", "d"]),
        (["--sort", "date"], ["d", "b", "c", "a"], ["a", "b", "c", "d"]),
        (["--sort", "title"], ["a", "b", "c", "d"], ["d", "b", "c", "a"]),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_creator_reverse_sort_changes_direction_but_keeps_id_ties(
    tmp_path, sort_arguments, descending, ascending, reverse
):
    albums = [
        {
            **_album(),
            "id": key * 22,
            "name": title,
            "release_date": date,
        }
        for key, title, date in [
            ("c", "Middle", "2024-01-02"),
            ("d", "Alpha", "2025-01-02"),
            ("b", "Middle", "2024-01-02"),
            ("a", "Zulu", "2023-01-02"),
        ]
    ]
    source = tmp_path / "albums.json"
    source.write_text(
        collection.serialize_collection(
            collection.build_collection(
                albums,
                artist_id=ARTIST_ID,
                market=None,
                page_size=10,
                collected_at=datetime.datetime.now(datetime.UTC),
            )
        ),
        encoding="utf-8",
    )
    output = tmp_path / "dashboard.yaml"
    with respx.mock(assert_all_mocked=True) as router:
        assert (
            creator.main(
                [
                    str(source),
                    "--output",
                    str(output),
                    *sort_arguments,
                    *(["-r"] if reverse else []),
                ]
            )
            == 0
        )
        assert not router.calls
    cards = yaml.safe_load(output.read_text("utf-8"))["views"][0]["sections"][
        0
    ]["cards"]
    expected = ascending if reverse else descending
    assert [
        card["tap_action"]["url_path"].rsplit("/", 1)[1] for card in cards
    ] == [key * 22 for key in expected]


@pytest.mark.parametrize("later_page", [False, True])
@pytest.mark.parametrize(
    ("message", "has_guidance"),
    [
        ("Invalid limit", True),
        ("Other error with private details", False),
        (None, False),
    ],
)
def test_invalid_limit_guidance_preserves_output_without_retry(
    tmp_path, capsys, later_page, message, has_guidance
):
    endpoint = f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    output = tmp_path / "artist.json"
    output.write_bytes(b"previous collection\n")
    responses = []
    if later_page:
        responses.append(
            httpx.Response(
                200,
                json={
                    "items": [_album()],
                    "total": 31,
                    "next": f"{endpoint}?offset=30&limit=30",
                },
            )
        )
    responses.append(
        httpx.Response(400, json={"error": {"status": 400, "message": message}})
    )
    with respx.mock(assert_all_mocked=True) as router:
        route = router.get(endpoint).mock(side_effect=responses)
        assert (
            getter.main(
                [
                    ARTIST_URL,
                    "--output",
                    str(output),
                    "-f",
                    "--access-token",
                    "fixture-token",
                    "--album-limit",
                    "30",
                    "--min-delay",
                    "0",
                ]
            )
            == 1
        )
        assert route.call_count == len(responses)
    diagnostic = capsys.readouterr().err
    assert "HTTP 400" in diagnostic
    assert ("Try a smaller --album-limit" in diagnostic) == has_guidance
    if has_guidance:
        assert "page size 30" in diagnostic
        assert "for example --album-limit 1" in diagnostic
    assert "private details" not in diagnostic
    assert output.read_bytes() == b"previous collection\n"


def _album() -> dict[str, object]:
    return {
        "id": ALBUM_ID,
        "name": "Original Album Title",
        "album_type": "album",
        "release_date": "2024-01-02",
        "release_date_precision": "day",
        "images": [
            {"url": "https://i.scdn.co/image/640", "width": 640, "height": 640},
            {"url": "https://i.scdn.co/image/300", "width": 300, "height": 300},
            {"url": "https://i.scdn.co/image/64", "width": 64, "height": 64},
        ],
        "external_urls": {
            "spotify": f"https://open.spotify.com/album/{ALBUM_ID}"
        },
        "provider_extension": {"preserved": True},
    }


def test_getter_preserves_raw_album_bodies_across_all_pages(
    tmp_path: pathlib.Path,
) -> None:
    endpoint = f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
    albums = [_album(), {**_album(), "id": "a" * 22}]
    output = tmp_path / "artist.json"
    with respx.mock(assert_all_mocked=True) as router:
        router.get(endpoint).mock(
            side_effect=[
                httpx.Response(
                    200,
                    json={
                        "items": albums[:1],
                        "total": 2,
                        "next": f"{endpoint}?offset=1&limit=1",
                    },
                ),
                httpx.Response(
                    200,
                    json={"items": albums[1:], "total": 2, "next": None},
                ),
            ]
        )
        assert (
            getter.main(
                [
                    ARTIST_URL,
                    "--output",
                    str(output),
                    "--access-token",
                    "fixture-token",
                    "--album-limit",
                    "1",
                    "--min-delay",
                    "0",
                ]
            )
            == 0
        )

    document = json.loads(output.read_text(encoding="utf-8"))
    assert document["contract_version"] == 1
    assert document["source"]["provider"] == "spotify"
    assert document["source"]["artist_id"] == ARTIST_ID
    assert document["source"]["market"] is None
    assert document["source"]["page_size"] == 1
    assert document["source"]["total"] == 2
    assert document["albums"] == albums
    collection.validate_contract_schema()


@pytest.mark.parametrize(
    ("minimums", "expected_url"),
    [
        ([], "https://i.scdn.co/image/300"),
        (
            ["--min-cover-width", "20", "--min-cover-height", "30"],
            "https://i.scdn.co/image/64",
        ),
        (
            ["--min-cover-width", "65", "--min-cover-height", "64"],
            "https://i.scdn.co/image/300",
        ),
        (["--min-cover-width", "301"], "https://i.scdn.co/image/640"),
        (["--min-cover-width", "1000"], "https://i.scdn.co/image/640"),
    ],
)
def test_creator_validates_collection_and_runs_without_network(
    tmp_path: pathlib.Path,
    minimums: list[str],
    expected_url: str,
) -> None:
    data = collection.build_collection(
        [_album()],
        artist_id=ARTIST_ID,
        market=None,
        page_size=50,
        collected_at=datetime.datetime.now(datetime.UTC),
    )
    source = tmp_path / "albums.json"
    source.write_text(collection.serialize_collection(data), encoding="utf-8")
    output = tmp_path / "dashboard.yaml"

    with respx.mock(assert_all_mocked=True) as router:
        assert (
            creator.main([str(source), "--output", str(output), *minimums]) == 0
        )
        assert not router.calls

    cards = yaml.safe_load(output.read_text(encoding="utf-8"))["views"][0][
        "sections"
    ][0]["cards"]
    assert cards[0]["image"]["media_content_id"] == expected_url


def test_creator_rejects_invalid_contract_and_preserves_output(
    tmp_path: pathlib.Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = tmp_path / "invalid.json"
    source.write_text(
        json.dumps(
            {
                "contract_version": 2,
                "source": {},
                "albums": [],
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "dashboard.yaml"
    output.write_text("existing output\n", encoding="utf-8")

    assert creator.main([str(source), "--output", str(output), "-f"]) == 1

    assert "data contract" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "existing output\n"


def test_schema_accepts_and_rejects_collections() -> None:
    schema_path = (
        pathlib.Path(__file__).parents[1]
        / "src"
        / "spotify_dashboards"
        / "spotify-albums.schema.json"
    )
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    instance = collection.build_collection(
        [_album()],
        artist_id=ARTIST_ID,
        market="DE",
        page_size=50,
        collected_at=datetime.datetime.now(datetime.UTC),
    )

    jsonschema.validate(
        instance, schema, format_checker=jsonschema.FormatChecker()
    )

    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(
            {**instance, "contract_version": 2},
            schema,
            format_checker=jsonschema.FormatChecker(),
        )
