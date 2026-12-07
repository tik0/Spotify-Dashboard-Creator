"""Test a wheel-installed CLI outside the source repository."""

import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

ARTIST_ID = "0vLsqW05dyLvjuKKftAEGA"
ALBUM_ID = "11uIA0NksKWJ2xjjTMvO8x"
ALBUM_URL = f"https://open.spotify.com/album/{ALBUM_ID}"
COVER_URL = "https://i.scdn.co/image/installed-cover"
NEWER_ALBUM_ID = "6FLO3ExDCl0GwkzjCQGq0x"
NEWER_ALBUM_URL = f"https://open.spotify.com/album/{NEWER_ALBUM_ID}"
NEWER_COVER_URL = "https://i.scdn.co/image/newer-installed-cover"


def _run(
    command: list[str], cwd: pathlib.Path, environment: dict[str, str]
) -> str:
    result = subprocess.run(
        command,
        cwd=cwd,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, (
        f"Command failed: {command}\n{result.stdout}\n{result.stderr}"
    )
    return result.stdout.strip()


@pytest.fixture(scope="module")
def installed_cli(
    tmp_path_factory: pytest.TempPathFactory,
    request: pytest.FixtureRequest,
) -> tuple[list[pathlib.Path], dict[str, str]]:
    repository = pathlib.Path(__file__).resolve().parents[1]
    workspace = tmp_path_factory.mktemp("installed-cli")
    assert not workspace.is_relative_to(repository)
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}
        and not key.startswith("SPOTIFY_")
    }
    distribution = workspace / "dist"
    _run(
        [
            "uv",
            "build",
            "--offline",
            "--wheel",
            "--no-sources",
            "--out-dir",
            str(distribution),
            str(repository),
        ],
        workspace,
        environment,
    )
    (wheel,) = distribution.glob("*.whl")
    virtual_environment = workspace / "venv"
    _run(
        [
            "uv",
            "venv",
            "--offline",
            "--python",
            sys.executable,
            str(virtual_environment),
        ],
        workspace,
        environment,
    )
    request.addfinalizer(lambda: shutil.rmtree(virtual_environment))
    scripts = virtual_environment / ("Scripts" if os.name == "nt" else "bin")
    python = scripts / ("python.exe" if os.name == "nt" else "python")
    requirements = workspace / "requirements.txt"
    _run(
        [
            "uv",
            "export",
            "--offline",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--format",
            "requirements-txt",
            "--output-file",
            str(requirements),
        ],
        repository,
        environment,
    )
    _run(
        [
            "uv",
            "pip",
            "sync",
            "--offline",
            "--python",
            str(python),
            str(requirements),
        ],
        workspace,
        environment,
    )
    _run(
        [
            "uv",
            "pip",
            "install",
            "--offline",
            "--no-deps",
            "--python",
            str(python),
            str(wheel),
        ],
        workspace,
        environment,
    )
    package_location = pathlib.Path(
        _run(
            [
                str(python),
                "-I",
                "-c",
                "import spotify_dashboards; print(spotify_dashboards.__file__)",
            ],
            workspace,
            environment,
        )
    )
    assert package_location.is_relative_to(virtual_environment)
    source_package = repository / "src" / "spotify_dashboards"
    for name in (
        "HA_template_die-drei-Fragezeichen.yaml",
        "spotify-albums.schema.json",
    ):
        assert (
            package_location.with_name(name).read_bytes()
            == (source_package / name).read_bytes()
        )
    site_packages = package_location.parent.parent
    shutil.copyfile(
        repository / "tests" / "installed_http.py",
        site_packages / "_ha_installed_http.py",
    )
    # A .pth hook also works when Python supplies its own sitecustomize.
    (site_packages / "_ha_installed_http.pth").write_text(
        "import _ha_installed_http\n", encoding="utf-8", newline="\n"
    )
    suffix = ".exe" if os.name == "nt" else ""
    commands = [
        scripts / f"spotify-getter{suffix}",
        scripts / f"ha-dashboard-creator{suffix}",
    ]
    return commands, environment


def test_installed_cli_version(
    installed_cli: tuple[list[pathlib.Path], dict[str, str]],
    tmp_path: pathlib.Path,
) -> None:
    commands, environment = installed_cli
    assert _run([str(commands[0]), "--version"], tmp_path, environment) == (
        "spotify-getter 0.2.0"
    )
    assert _run([str(commands[1]), "--version"], tmp_path, environment) == (
        "ha-dashboard-creator 0.2.0"
    )


def test_installed_live_acceptance_harness(
    installed_cli: tuple[list[pathlib.Path], dict[str, str]],
    tmp_path: pathlib.Path,
) -> None:
    commands, environment = installed_cli
    python = commands[0].with_name(
        "python.exe" if os.name == "nt" else "python"
    )
    endpoint = (
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
        "?include_groups=album&limit=50"
    )
    (tmp_path / "responses.json").write_text(
        json.dumps(
            {
                "POST https://accounts.spotify.com/api/token": {
                    "access_token": "fixture-issued-token",
                },
                f"GET {endpoint}": {"items": [], "total": 0, "next": None},
            }
        ),
        encoding="utf-8",
    )
    environment = {
        **environment,
        "HA_TEST_FIXTURES": str(tmp_path),
        "HA_TEST_REQUESTS": str(tmp_path / "requests.log"),
        "SPOTIFY_CLIENT_ID": "fixture-private-client",
        "SPOTIFY_CLIENT_SECRET": "fixture-private-secret",
    }
    repository = pathlib.Path(__file__).resolve().parents[1]
    evidence = tmp_path / "evidence"
    output = tmp_path / "dashboard.yaml"
    stdout = _run(
        [
            str(python),
            "-I",
            str(repository / "scripts" / "live_acceptance.py"),
            f"https://open.spotify.com/artist/{ARTIST_ID}",
            "--allow-live",
            "--max-attempts",
            "2",
            "--output",
            str(output),
            "--evidence",
            str(evidence),
        ],
        tmp_path,
        environment,
    )
    assert "Acceptance complete: 2/2 API attempts." in stdout
    assert (
        yaml.safe_load(output.read_text())["views"][0]["sections"][0]["cards"]
        == []
    )
    result_text = (evidence / "result.json").read_text()
    result = json.loads(result_text)
    assert result["checks"] == {
        "token_endpoint_succeeded": True,
        "album_access_succeeded": True,
        "complete_catalogue_and_dashboard": True,
    }
    for secret in (
        "fixture-issued-token",
        "fixture-private-client",
        "fixture-private-secret",
    ):
        assert secret not in result_text + stdout
    assert (tmp_path / "requests.log").read_text().splitlines() == [
        "POST https://accounts.spotify.com/api/token",
        f"GET {endpoint}",
    ]


@pytest.mark.parametrize(
    "custom_template",
    [False, True],
    ids=["default-template", "custom-template"],
)
def test_installed_cli_creates_dashboard(
    installed_cli: tuple[list[pathlib.Path], dict[str, str]],
    tmp_path: pathlib.Path,
    custom_template: bool,
) -> None:
    commands, environment = installed_cli
    endpoint = (
        f"https://api.spotify.com/v1/artists/{ARTIST_ID}/albums"
        "?include_groups=album&limit=50"
    )
    responses = {
        "POST https://accounts.spotify.com/api/token": {
            "access_token": "fixture-token"
        },
        f"GET {endpoint}": {
            "items": [
                {
                    "id": ALBUM_ID,
                    "name": "Original Album Title",
                    "album_type": "album",
                    "release_date": "2024-01-02",
                    "release_date_precision": "day",
                    "total_tracks": 1,
                    "images": [{"url": COVER_URL}],
                    "external_urls": {"spotify": ALBUM_URL},
                },
                {
                    "id": NEWER_ALBUM_ID,
                    "name": "Newer Album: Unchanged Name",
                    "album_type": "album",
                    "release_date": "2025-01-02",
                    "release_date_precision": "day",
                    "total_tracks": 1,
                    "images": [{"url": NEWER_COVER_URL}],
                    "external_urls": {"spotify": NEWER_ALBUM_URL},
                },
            ],
            "total": 2,
            "next": None,
        },
    }
    (tmp_path / "responses.json").write_text(
        json.dumps(responses), encoding="utf-8"
    )
    requests = tmp_path / "requests.log"
    environment = {
        **environment,
        "HA_TEST_FIXTURES": str(tmp_path),
        "HA_TEST_REQUESTS": str(requests),
    }
    python = commands[0].with_name(
        "python.exe" if os.name == "nt" else "python"
    )
    _run(
        [
            str(python),
            "-I",
            "-c",
            "import sys; assert '_ha_installed_http' in sys.modules",
        ],
        tmp_path,
        environment,
    )
    output = tmp_path / "Artist dashboard.yaml"
    collection = tmp_path / "Spotify albums.json"
    template = tmp_path / "Custom template.yaml"
    template_text = (
        "views:\n"
        "  - type: sections\n"
        "    sections:\n"
        "      - type: grid\n"
        "        cards:\n"
        "          - type: markdown\n"
        "            content: Keep this card\n"
        "          - type: picture\n"
        "            image:\n"
        f"              media_content_id: {COVER_URL}\n"
        "            tap_action:\n"
        "              action: url\n"
        f"              url_path: {ALBUM_URL}\n"
        "            grid_options:\n"
        "              columns: 3\n"
        "              rows: auto\n"
    )
    template_arguments: list[str] = []
    if custom_template:
        template.write_text(template_text, encoding="utf-8", newline="\n")
        template_arguments = ["--template", str(template)]
    _run(
        [
            str(commands[0]),
            f"https://open.spotify.com/artist/{ARTIST_ID}",
            "--output",
            str(collection),
            "--client-id",
            "fixture-client",
            "--client-secret",
            "fixture-secret",
        ],
        tmp_path,
        environment,
    )
    _run(
        [
            str(commands[1]),
            str(collection),
            "--output",
            str(output),
            *template_arguments,
        ],
        tmp_path,
        environment,
    )
    document = yaml.safe_load(output.read_text(encoding="utf-8"))
    cards = document["views"][0]["sections"][0]["cards"]
    if custom_template:
        assert template.read_text("utf-8") == template_text
        assert cards.pop(0) == {
            "type": "markdown",
            "content": "Keep this card",
        }
    assert [
        (
            card["type"],
            card["alt_text"],
            card["tap_action"],
            card["image"]["media_content_id"],
            card["grid_options"],
        )
        for card in cards
    ] == [
        (
            "picture",
            "Newer Album: Unchanged Name",
            {"action": "url", "url_path": NEWER_ALBUM_URL},
            NEWER_COVER_URL,
            {"columns": 3 if custom_template else 6, "rows": "auto"},
        ),
        (
            "picture",
            "Original Album Title",
            {"action": "url", "url_path": ALBUM_URL},
            COVER_URL,
            {"columns": 3 if custom_template else 6, "rows": "auto"},
        ),
    ]
    assert requests.read_text("utf-8").splitlines() == [
        key
        for key in responses
        if key.startswith(("POST ", "GET https://api."))
    ]
