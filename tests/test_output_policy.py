"""Verify early output refusal and explicit, write-only replacement."""

import datetime
import json
import pathlib

import httpx
import pytest
import respx
import yaml

from spotify_dashboards import collection, creator, files, getter

_ARTIST = "0vLsqW05dyLvjuKKftAEGA"
_URL = f"https://open.spotify.com/artist/{_ARTIST}"


@pytest.mark.parametrize("tool", [getter, creator])
@pytest.mark.parametrize("kind", ["file", "directory"])
def test_existing_output_stops_before_other_work(
    tmp_path, monkeypatch, capsys, tool, kind
):
    output = tmp_path / "output"
    if kind == "file":
        output.write_bytes(b"\xffnot readable output")
    else:
        output.mkdir()

    def unexpected(*args, **kwargs):
        pytest.fail(
            "No input, authentication, template or HTTP work is allowed"
        )

    monkeypatch.setattr(
        getter.authentication, "resolve_authentication", unexpected
    )
    monkeypatch.setattr(collection, "load_collection", unexpected)
    monkeypatch.setattr(httpx, "Client", unexpected)
    logs = tmp_path / "logs"
    assert (
        tool.main(
            ["invalid input", "--output", str(output), "--log-dir", str(logs)]
        )
        == 1
    )
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "Output file already exists. Use -f to overwrite it.\n"
    )
    assert not logs.exists()
    if kind == "file":
        assert output.read_bytes() == b"\xffnot readable output"


@pytest.mark.parametrize("force", [False, True])
def test_creator_writes_fresh_output_without_reading_it(
    tmp_path, monkeypatch, capsys, force
):
    source = tmp_path / "albums.json"
    document = collection.build_collection(
        [],
        artist_id=_ARTIST,
        market=None,
        page_size=10,
        collected_at=datetime.datetime.now(datetime.UTC),
    )
    source.write_text(collection.serialize_collection(document), "utf-8")
    output = tmp_path / "dashboard.yaml"
    if force:
        output.write_bytes(b"\xffnot valid YAML")

    original_read = pathlib.Path.open

    def checked_open(path, *args, **kwargs):
        if path == output:
            pytest.fail("Previous dashboard must not be read")
        return original_read(path, *args, **kwargs)

    with monkeypatch.context() as guarded:
        guarded.setattr(pathlib.Path, "open", checked_open)
        arguments = [str(source), "--output", str(output), "--verbose"]
        assert creator.main([*arguments, *(["-f"] if force else [])]) == 0
    assert yaml.safe_load(output.read_text("utf-8"))["views"]
    report = capsys.readouterr().out
    assert "Albums written: 0" in report


@pytest.mark.parametrize("force", [False, True])
def test_getter_writes_fresh_output(tmp_path, force):
    output = tmp_path / "albums.json"
    if force:
        output.write_bytes(b"\xffnot valid JSON")
    with respx.mock(assert_all_mocked=True) as router:
        router.get(
            f"https://api.spotify.com/v1/artists/{_ARTIST}/albums"
        ).respond(200, json={"items": [], "total": 0, "next": None})
        assert (
            getter.main(
                [
                    _URL,
                    "--output",
                    str(output),
                    "--access-token",
                    "fixture-token",
                    "--min-delay",
                    "0",
                    *(["-f"] if force else []),
                ]
            )
            == 0
        )
    assert json.loads(output.read_text("utf-8"))["albums"] == []


def test_non_force_publication_does_not_replace_late_output(tmp_path):
    output = tmp_path / "output.json"
    files.check_output(str(output), force=False)
    output.write_bytes(b"created by another process")
    with pytest.raises(
        getter.domain.ApplicationError, match="Use -f to overwrite"
    ):
        files.publish(output, "new data", replace_existing=False)
    assert output.read_bytes() == b"created by another process"
    assert list(tmp_path.iterdir()) == [output]


@pytest.mark.parametrize("tool", [getter, creator])
def test_dangling_output_symlink_is_not_treated_as_missing(
    tmp_path, capsys, tool
):
    output = tmp_path / "output"
    try:
        output.symlink_to(tmp_path / "missing")
    except OSError:
        pytest.skip("Symlink creation is not available for this account")
    assert tool.main(["invalid input", "--output", str(output)]) == 1
    assert "Use -f to overwrite" in capsys.readouterr().err
    assert output.is_symlink()


@pytest.mark.parametrize("tool", [getter, creator])
def test_force_keeps_existing_output_on_validation_failure(
    tmp_path, capsys, tool
):
    output = tmp_path / "output"
    output.write_bytes(b"keep previous output")
    assert tool.main(["invalid input", "--output", str(output), "-f"]) == 1
    assert "already exists" not in capsys.readouterr().err
    assert output.read_bytes() == b"keep previous output"
