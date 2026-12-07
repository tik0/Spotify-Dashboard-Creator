"""Test the opt-in acceptance command without live HTTP."""

import importlib.util
import json
import pathlib
import socket

import httpx
import pytest
import yaml

import spotify_dashboards
from spotify_dashboards import dashboard, spotify

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "live_acceptance.py"
ARTIST = "0vLsqW05dyLvjuKKftAEGA"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("Acceptance tests must not open real connections.")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)


def _load():
    spec = importlib.util.spec_from_file_location("live_acceptance", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_acceptance_requires_consent_before_http(tmp_path, monkeypatch) -> None:
    harness = _load()

    def forbidden(*args, **kwargs):
        pytest.fail("No request is allowed without consent.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    with pytest.raises(SystemExit) as result:
        harness.main(
            [
                f"https://open.spotify.com/artist/{ARTIST}",
                "--output",
                str(tmp_path / "dashboard.yaml"),
                "--evidence",
                str(tmp_path / "evidence"),
                "--max-attempts",
                "2",
            ]
        )
    assert result.value.code == 2
    assert not (tmp_path / "evidence").exists()


@pytest.fixture
def acceptance(tmp_path, monkeypatch):
    harness = _load()
    monkeypatch.setattr(
        spotify_dashboards,
        "__file__",
        str(tmp_path / "installed" / "__init__.py"),
    )
    for key in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SPOTIFY_ACCESS_TOKEN", "acceptance-private-token")
    monkeypatch.setattr(spotify, "_sleep", lambda seconds: None)
    output = tmp_path / "dashboard.yaml"
    output.write_bytes(dashboard.template_path().read_bytes())
    arguments = [
        f"https://open.spotify.com/artist/{ARTIST}",
        "--output",
        str(output),
        "--evidence",
        str(tmp_path / "evidence"),
        "--max-attempts",
        "2",
        "--allow-live",
        "-f",
    ]
    return harness, arguments, output


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("token_request", [False, True])
def test_acceptance_stops_repeated_429_at_exact_cap(
    acceptance, tmp_path, monkeypatch, existing, token_request
) -> None:
    harness, arguments, output = acceptance
    before = output.read_bytes() if existing else None
    if not existing:
        output.unlink()
    if token_request:
        monkeypatch.delenv("SPOTIFY_ACCESS_TOKEN")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "acceptance-private-client")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "acceptance-private-secret")
    requests = []
    waits = []

    def reply(transport, request):
        requests.append(request)
        return httpx.Response(
            429,
            headers={"Retry-After": "1"},
            json={"error": {"status": 429, "message": "Quota blocked"}},
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    monkeypatch.setattr(spotify, "_sleep", waits.append)
    assert harness.main(arguments) == 1
    assert len(requests) == 2
    if existing:
        assert output.read_bytes() == before
    else:
        assert not output.exists()
    result = json.loads((tmp_path / "evidence" / "result.json").read_text())
    assert result["status"] == "incomplete"
    assert result["attempts"] == 2
    assert result["budget_exhausted"] is True
    assert [row["status"] for row in result["responses"]] == [429, 429]
    assert waits == [0.01, 1, 0.01]


@pytest.mark.parametrize("maximum, expected", [(1, 1), (2, 1), (3, 0)])
def test_acceptance_counts_token_and_pages_and_redacts_evidence(
    acceptance, tmp_path, monkeypatch, maximum, expected
) -> None:
    harness, arguments, output = acceptance
    before = output.read_bytes()
    monkeypatch.delenv("SPOTIFY_ACCESS_TOKEN")
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "acceptance-private-client")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "acceptance-private-secret")
    arguments[arguments.index("--max-attempts") + 1] = str(maximum)
    arguments.extend(["--album-limit", "1"])
    calls = []

    def reply(transport, request):
        calls.append(request)
        if request.url.host == "accounts.spotify.com":
            return httpx.Response(
                200, json={"access_token": "acceptance-private-issued-token"}
            )
        if len(calls) == 2:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "a" * 22,
                            "name": " First Album ",
                            "release_date": "2025",
                            "release_date_precision": "year",
                            "images": [],
                        }
                    ],
                    "total": 2,
                    "next": (
                        f"https://api.spotify.com/v1/artists/{ARTIST}/albums"
                        "?offset=1&limit=1"
                    ),
                    "public_text": " Original public text ",
                },
            )
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "b" * 22,
                        "name": "Second Album",
                        "release_date": "2026",
                        "release_date_precision": "year",
                        "images": [],
                    }
                ],
                "total": 2,
                "next": None,
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    assert harness.main(arguments) == expected
    assert len(calls) == maximum
    evidence = (tmp_path / "evidence" / "result.json").read_text()
    for secret in (
        "acceptance-private-client",
        "acceptance-private-secret",
        "acceptance-private-issued-token",
    ):
        assert secret not in evidence
    result = json.loads(evidence)
    assert result["checks"]["token_endpoint_succeeded"] is True
    assert result["checks"]["complete_catalogue_and_dashboard"] is (
        expected == 0
    )
    if maximum > 1:
        assert result["responses"][1]["body"]["public_text"] == (
            " Original public text "
        )
    if expected:
        assert output.read_bytes() == before
    else:
        cards = yaml.safe_load(output.read_text())["views"][0]["sections"][0][
            "cards"
        ]
        assert [card["name"] for card in cards] == [
            "Second Album",
            " First Album ",
        ]


@pytest.mark.parametrize(
    "failure",
    [
        "http400",
        "http401",
        "http403",
        "http500",
        "nonjson",
        "transport",
        "missing-retry",
        "bad-shape",
        "changed-total",
        "interrupted",
    ],
)
def test_acceptance_reports_failures_without_replacing_output(
    acceptance, tmp_path, monkeypatch, failure
):
    harness, arguments, output = acceptance
    before = output.read_bytes()
    calls = []

    def reply(transport, request):
        calls.append(request)
        if failure.startswith("http"):
            return httpx.Response(
                int(failure[4:]),
                json={
                    "error": "Echo acceptance-private-token",
                    "secret": "nested-private-value",
                    "echo": "Echo nested-private-value",
                },
            )
        if failure == "transport":
            raise httpx.ConnectError("acceptance-private-token")
        if failure == "interrupted":
            raise KeyboardInterrupt
        if failure == "nonjson":
            return httpx.Response(200, text="private unparsed body")
        if failure == "missing-retry":
            return httpx.Response(429, json={"error": "Quota blocked"})
        if failure == "changed-total" and len(calls) == 1:
            return httpx.Response(
                200,
                json={
                    "items": [],
                    "total": 1,
                    "next": (
                        f"https://api.spotify.com/v1/artists/{ARTIST}/albums"
                        "?offset=1"
                    ),
                },
            )
        if failure == "changed-total":
            return httpx.Response(
                200, json={"items": [], "total": 0, "next": None}
            )
        return httpx.Response(200, json={"items": [], "total": 0})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    assert harness.main(arguments) == 1
    assert output.read_bytes() == before
    text = (tmp_path / "evidence" / "result.json").read_text()
    assert "acceptance-private-token" not in text
    assert "nested-private-value" not in text
    assert "private unparsed body" not in text
    result = json.loads(text)
    assert result["status"] == "incomplete"
    assert result["checks"]["complete_catalogue_and_dashboard"] is False
    assert result["diagnostics"]
    if failure == "changed-total":
        assert "changed during pagination" in result["diagnostics"]


def test_acceptance_rejects_source_tree_installation(
    tmp_path, monkeypatch
) -> None:
    harness = _load()
    with pytest.raises(SystemExit) as result:
        harness.main(
            [
                f"https://open.spotify.com/artist/{ARTIST}",
                "--output",
                str(tmp_path / "dashboard.yaml"),
                "--evidence",
                str(tmp_path / "evidence"),
                "--max-attempts",
                "1",
                "--allow-live",
            ]
        )
    assert result.value.code == 2
    assert not (tmp_path / "evidence").exists()


@pytest.mark.parametrize("maximum", ["0", "-1", "invalid"])
def test_acceptance_requires_positive_finite_budget(
    acceptance, monkeypatch, maximum
) -> None:
    harness, arguments, output = acceptance
    arguments[arguments.index("--max-attempts") + 1] = maximum
    with pytest.raises(SystemExit) as result:
        harness.main(arguments)
    assert result.value.code == 2


def test_acceptance_does_not_replace_packaged_template(
    acceptance, monkeypatch
) -> None:
    harness, arguments, output = acceptance
    arguments[arguments.index("--output") + 1] = str(dashboard.template_path())
    with pytest.raises(SystemExit) as result:
        harness.main(arguments)
    assert result.value.code == 2


@pytest.mark.parametrize("final_status", [200, 400])
def test_acceptance_honors_timing_and_reports_quota_recovery(
    acceptance, tmp_path, monkeypatch, final_status
) -> None:
    harness, arguments, output = acceptance
    arguments.extend(["--rate-limit", "1", "--min-delay", "125"])
    now = 0.0
    attempts = []
    waits = []

    def sleep(seconds):
        nonlocal now
        waits.append(seconds)
        now += seconds

    def reply(transport, request):
        attempts.append(now)
        if len(attempts) == 1:
            return httpx.Response(
                429, headers={"Retry-After": "2"}, json={"error": "quota"}
            )
        return httpx.Response(
            final_status, json={"items": [], "total": 0, "next": None}
        )

    monkeypatch.setattr(spotify, "_sleep", sleep)
    monkeypatch.setattr(spotify, "_monotonic", lambda: now)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    assert harness.main(arguments) == (0 if final_status == 200 else 1)
    assert attempts == [0.125, 30.125]
    assert waits == [0.125, 2, 0.125, 27.875]
    result = json.loads((tmp_path / "evidence" / "result.json").read_text())
    assert result["quota_encountered"] is True
    assert result["quota_blocked"] is False
    assert result["responses"][0]["retry_after"] == "2"


def test_acceptance_creator_does_not_download_cover_images(
    acceptance, tmp_path, monkeypatch
) -> None:
    harness, arguments, output = acceptance
    arguments[arguments.index("--max-attempts") + 1] = "1"
    calls = []

    def reply(transport, request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "a" * 22,
                        "name": "  Original Album  ",
                        "release_date": "2026",
                        "release_date_precision": "year",
                        "images": [{"url": "https://i.scdn.co/image/current"}],
                    }
                ],
                "total": 1,
                "next": None,
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    assert harness.main(arguments) == 0
    assert len(calls) == 1
    assert "  Original Album  " in output.read_text()
    result = json.loads((tmp_path / "evidence" / "result.json").read_text())
    assert result["attempts"] == 1
    assert result["checks"]["token_endpoint_succeeded"] is False
    assert result["checks"]["album_access_succeeded"] is True


def test_acceptance_missing_credentials_is_pending_without_requests(
    acceptance, tmp_path, monkeypatch
) -> None:
    harness, arguments, output = acceptance
    monkeypatch.delenv("SPOTIFY_ACCESS_TOKEN")
    assert harness.main(arguments) == 1
    result = json.loads((tmp_path / "evidence" / "result.json").read_text())
    assert result["attempts"] == 0
    assert result["status"] == "incomplete"
    assert "Provide developer credentials" in result["diagnostics"]


def test_acceptance_refuses_to_persist_secret_echoed_in_dashboard(
    acceptance, tmp_path, monkeypatch
) -> None:
    harness, arguments, output = acceptance
    before = output.read_bytes()

    def reply(transport, request):
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "a" * 22,
                        "name": "Echo acceptance-private-token",
                        "release_date": "2026",
                        "release_date_precision": "year",
                        "images": [],
                    }
                ],
                "total": 1,
                "next": None,
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    assert harness.main(arguments) == 1
    assert output.read_bytes() == before
    text = (tmp_path / "evidence" / "result.json").read_text()
    assert "acceptance-private-token" not in text
    assert "credential value; not published" in text


def test_acceptance_requires_a_new_evidence_directory(
    acceptance, tmp_path
) -> None:
    harness, arguments, output = acceptance
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    sentinel = evidence / "result.json"
    sentinel.write_text("Previous evidence")
    assert harness.main(arguments) == 1
    assert sentinel.read_text() == "Previous evidence"


def test_acceptance_refuses_existing_output_without_force(
    acceptance, tmp_path, monkeypatch, capsys
) -> None:
    harness, arguments, output = acceptance
    arguments.remove("-f")
    before = output.read_bytes()

    def forbidden(*args, **kwargs):
        pytest.fail("No request is allowed for an existing output.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    assert harness.main(arguments) == 1
    assert (
        "Output file already exists. Use -f to overwrite it."
        in capsys.readouterr().err
    )
    assert output.read_bytes() == before
    assert not (tmp_path / "evidence").exists()


def test_acceptance_refuses_dangling_output_symlink_without_force(
    acceptance, tmp_path, monkeypatch, capsys
) -> None:
    harness, arguments, output = acceptance
    arguments.remove("-f")
    output.unlink()
    target = tmp_path / "missing-target.yaml"
    try:
        output.symlink_to(target)
    except OSError:
        pytest.skip("This system cannot create symbolic links.")

    def forbidden(*args, **kwargs):
        pytest.fail("No request is allowed for an existing output.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    assert harness.main(arguments) == 1
    assert (
        "Output file already exists. Use -f to overwrite it."
        in capsys.readouterr().err
    )
    assert not target.exists()
    assert not (tmp_path / "evidence").exists()


def test_acceptance_preserves_output_created_during_the_run(
    acceptance, tmp_path, monkeypatch
) -> None:
    harness, arguments, output = acceptance
    arguments.remove("-f")
    output.unlink()

    def reply(transport, request):
        output.write_text("Another process created this file.")
        return httpx.Response(200, json={"items": [], "total": 0, "next": None})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    assert harness.main(arguments) == 1
    assert output.read_text() == "Another process created this file."
    text = (tmp_path / "evidence" / "result.json").read_text()
    assert "Output file already exists. Use -f to overwrite it." in text


@pytest.mark.parametrize(
    "option,value",
    [
        ("--album-limit", "0"),
        ("--album-limit", "51"),
        ("--rate-limit", "0"),
        ("--min-delay", "-1"),
    ],
)
def test_acceptance_rejects_bad_timing_or_page_limits(
    acceptance, option, value
):
    harness, arguments, output = acceptance
    arguments.extend([option, value])
    with pytest.raises(SystemExit) as result:
        harness.main(arguments)
    assert result.value.code == 2


def test_acceptance_requires_explicit_budget(acceptance) -> None:
    harness, arguments, output = acceptance
    index = arguments.index("--max-attempts")
    del arguments[index : index + 2]
    with pytest.raises(SystemExit) as result:
        harness.main(arguments)
    assert result.value.code == 2
