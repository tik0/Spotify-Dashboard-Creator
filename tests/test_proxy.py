"""Check environment proxy routing and safe getter failures."""

import http.server
import json
import pathlib
import ssl
import threading

import httpx
import pytest

from spotify_dashboards import getter

_ARTIST = "0vLsqW05dyLvjuKKftAEGA"
_URL = f"https://open.spotify.com/artist/{_ARTIST}"


@pytest.fixture
def proxy_environment(monkeypatch):
    for name in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
        "REQUEST_METHOD",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")


def _arguments(output: pathlib.Path) -> list[str]:
    return [
        _URL,
        "--output",
        str(output),
        "-f",
        "--client-id",
        "fixture-client",
        "--client-secret",
        "fixture-secret",
        "--min-delay",
        "0",
    ]


@pytest.mark.parametrize(
    ("status", "message"),
    [
        (407, "proxy requires authentication (HTTP 407)"),
        (403, "proxy could not establish an HTTPS tunnel"),
    ],
)
def test_proxy_connect_rejection_is_actionable_and_private(
    tmp_path, monkeypatch, capsys, proxy_environment, status, message
):
    attempts = []

    class Proxy(http.server.BaseHTTPRequestHandler):
        def do_CONNECT(self):
            attempts.append(
                (self.path, self.headers.get("Proxy-Authorization"))
            )
            self.send_response(status, "private-proxy-detail")
            self.end_headers()

        def log_message(self, format, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            monkeypatch.setenv(
                "HTTPS_PROXY",
                f"http://fixture-user:fixture-password@127.0.0.1:"
                f"{server.server_port}",
            )
            output = tmp_path / "albums.json"
            original = b"previous collection\n"
            output.write_bytes(original)
            logs = tmp_path / "logs"
            assert (
                getter.main(
                    [
                        *_arguments(output),
                        "--verbose",
                        "--log-level",
                        "TRACE",
                        "--log-dir",
                        str(logs),
                    ]
                )
                == 1
            )
        finally:
            server.shutdown()
            thread.join(timeout=5)

    assert len(attempts) == 1
    assert attempts[0][0] == "accounts.spotify.com:443"
    assert attempts[0][1].startswith("Basic ")
    assert output.read_bytes() == original
    captured = capsys.readouterr()
    assert message in captured.err
    assert f"HTTP {status}" in captured.err
    diagnostic = next(logs.glob("*.log")).read_text("utf-8")
    for text in (captured.out, captured.err, diagnostic):
        for secret in (
            "fixture-user",
            "fixture-password",
            "private-proxy-detail",
            attempts[0][1],
        ):
            assert secret not in text


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({"HTTPS_PROXY": "http://proxy.example:8080"}, "proxy.example"),
        ({"https_proxy": "http://proxy.example:8080"}, "proxy.example"),
        ({"ALL_PROXY": "http://fallback.example:8080"}, "fallback.example"),
        ({"all_proxy": "http://fallback.example:8080"}, "fallback.example"),
        (
            {
                "HTTPS_PROXY": "http://proxy.example:8080",
                "ALL_PROXY": "http://fallback.example:8080",
            },
            "proxy.example",
        ),
        (
            {
                "HTTPS_PROXY": "http://upper.example:8080",
                "https_proxy": "http://lower.example:8080",
            },
            "lower.example",
        ),
        (
            {
                "HTTPS_PROXY": "http://proxy.example:8080",
                "NO_PROXY": ".spotify.com",
            },
            None,
        ),
        (
            {
                "https_proxy": "http://proxy.example:8080",
                "no_proxy": "*",
            },
            None,
        ),
        ({"HTTP_PROXY": "http://http-only.example:8080"}, None),
        ({"http_proxy": "http://http-only.example:8080"}, None),
        (
            {"HTTPS_PROXY": "https://tls-proxy.example:8443"},
            "tls-proxy.example",
        ),
        ({"WSL_PAC_URL": "http://pac.example/proxy.pac"}, None),
    ],
)
@pytest.mark.parametrize("ignore_certificates", [False, True])
def test_environment_routes_token_and_all_album_pages(
    tmp_path,
    monkeypatch,
    capsys,
    proxy_environment,
    settings,
    expected,
    ignore_certificates,
):
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    transports = {}
    attempts = []
    initialize = httpx.HTTPTransport.__init__

    def initialize_transport(self, *args, **kwargs):
        proxy = kwargs.get("proxy")
        transports[self] = proxy.url.host if proxy else None
        initialize(self, *args, **kwargs)

    def reply(self, request):
        context = self._pool._ssl_context
        assert context.verify_mode == (
            ssl.CERT_NONE if ignore_certificates else ssl.CERT_REQUIRED
        )
        assert context.check_hostname is not ignore_certificates
        attempts.append((request.url.host, transports[self]))
        if request.url.host == "accounts.spotify.com":
            body = {"access_token": "fixture-token", "token_type": "Bearer"}
        else:
            body = {
                "items": [{"id": "a" * 22}],
                "total": 2,
                "next": (
                    f"https://api.spotify.com/v1/artists/{_ARTIST}/albums"
                    "?offset=1&limit=1"
                    if "offset" not in request.url.params
                    else None
                ),
            }
        return httpx.Response(200, json=body)

    monkeypatch.setattr(httpx.HTTPTransport, "__init__", initialize_transport)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    output = tmp_path / "albums.json"
    options = ["--ignore-certificate-errors"] if ignore_certificates else []
    assert (
        getter.main([*_arguments(output), "--album-limit", "1", *options]) == 0
    )
    assert ("can be intercepted" in capsys.readouterr().err) == (
        ignore_certificates
    )
    assert attempts == [
        ("accounts.spotify.com", expected),
        ("api.spotify.com", expected),
        ("api.spotify.com", expected),
    ]
    assert len(json.loads(output.read_text("utf-8"))["albums"]) == 2


@pytest.mark.parametrize(
    ("name", "value", "category", "reason"),
    [
        (
            "HTTPS_PROXY",
            "invalid://fixture-user:fixture-password@proxy.example",
            "proxy configuration",
            "unsupported proxy scheme",
        ),
        (
            "HTTPS_PROXY",
            "http://proxy.example:invalid-private-port",
            "proxy configuration",
            "invalid URL port",
        ),
        (
            "SSL_CERT_FILE",
            "missing-private-certificate.pem",
            "TLS certificate configuration",
            "file or directory not found",
        ),
    ],
)
def test_invalid_environment_is_reported_without_private_details(
    tmp_path,
    monkeypatch,
    capsys,
    proxy_environment,
    name,
    value,
    category,
    reason,
):
    monkeypatch.setenv(name, value)
    output = tmp_path / "albums.json"
    output.write_bytes(b"previous collection\n")
    assert getter.main(_arguments(output)) == 1
    captured = capsys.readouterr()
    assert category in captured.err
    assert reason in captured.err
    assert "No HTTP request was sent" in captured.err
    assert value not in captured.err
    assert "fixture-password" not in captured.err
    assert output.read_bytes() == b"previous collection\n"


@pytest.mark.parametrize(
    ("error", "category", "reason"),
    [
        (
            ValueError("private setup detail fixture-password"),
            "HTTP client configuration",
            "invalid configuration value",
        ),
        (
            ssl.SSLError("private certificate detail fixture-password"),
            "TLS certificate configuration",
            "SSL context setup failed",
        ),
        (
            PermissionError("private path fixture-password"),
            "HTTP client configuration",
            "permission denied",
        ),
        (
            UnicodeEncodeError(
                "ascii", "private-password-\u00e4", 17, 18, "private reason"
            ),
            "HTTP client configuration",
            "unsupported character encoding",
        ),
    ],
)
def test_setup_failure_reports_safe_category_with_verification_disabled(
    tmp_path, monkeypatch, capsys, proxy_environment, error, category, reason
):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(httpx, "Client", fail)
    output = tmp_path / "albums.json"
    output.write_bytes(b"previous collection\n")
    logs = tmp_path / "logs"
    assert (
        getter.main(
            [
                *_arguments(output),
                "--ignore-certificate-errors",
                "--log-dir",
                str(logs),
                "--log-level",
                "TRACE",
            ]
        )
        == 1
    )
    captured = capsys.readouterr()
    diagnostic = next(logs.glob("*.log")).read_text("utf-8")
    for text in (captured.err, diagnostic):
        assert category in text
        assert reason in text
        assert type(error).__name__ in text
        assert "No HTTP request was sent" in text
        assert "private" not in text
        assert "fixture-password" not in text
    assert output.read_bytes() == b"previous collection\n"


def test_ignore_certificates_bypasses_invalid_ca_environment(
    tmp_path, monkeypatch, capsys, proxy_environment
):
    monkeypatch.setenv("SSL_CERT_FILE", "missing-private-certificate.pem")

    def reply(self, request):
        assert self._pool._ssl_context.verify_mode == ssl.CERT_NONE
        if request.url.host == "accounts.spotify.com":
            return httpx.Response(200, json={"access_token": "fixture-token"})
        return httpx.Response(200, json={"items": [], "total": 0, "next": None})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", reply)
    output = tmp_path / "albums.json"
    assert (
        getter.main([*_arguments(output), "--ignore-certificate-errors"]) == 0
    )
    assert "can be intercepted" in capsys.readouterr().err
    assert json.loads(output.read_text("utf-8"))["albums"] == []
