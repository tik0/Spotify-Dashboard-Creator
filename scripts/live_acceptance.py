"""Check an installed dashboard app with an explicit live-request budget."""

import argparse
import contextlib
import datetime
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest.mock
from collections.abc import Sequence

import httpx

import spotify_dashboards
from spotify_dashboards import (
    creator,
    dashboard,
    domain,
    files,
    getter,
    shapes,
    spotify,
)

_ROOT = pathlib.Path(__file__).resolve().parents[1]


class _Arguments(argparse.Namespace):
    """Store the acceptance command's parsed options."""

    artist_url: str
    output: str
    force: bool
    evidence: str
    max_attempts: int
    allow_live: bool
    market: str | None
    sort: str
    album_limit: int
    rate_limit: int
    min_delay: int


class _Capture:
    """Count API attempts at the transport boundary and redact responses."""

    def __init__(self, maximum: int) -> None:
        self.maximum = maximum
        self.attempts = 0
        self.exhausted = False
        self.responses: list[dict[str, object]] = []
        self.secrets = {
            value.strip()
            for key, value in os.environ.items()
            if key
            in {
                "SPOTIFY_CLIENT_ID",
                "SPOTIFY_CLIENT_SECRET",
                "SPOTIFY_ACCESS_TOKEN",
            }
            and value.strip()
        }

    def redact(self, value: object) -> str:
        return spotify._redacted_json(value, self.secrets)

    def exhausted_error(self) -> spotify.SpotifyError:
        self.exhausted = True
        return spotify.SpotifyError(
            "Acceptance API-attempt budget exhausted; acceptance incomplete."
        )


def _run(
    args: _Arguments, output: pathlib.Path, capture: _Capture
) -> tuple[int, str]:
    original = httpx.HTTPTransport.handle_request

    def handle(
        transport: httpx.HTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        api = request.url.host in {"accounts.spotify.com", "api.spotify.com"}
        record: dict[str, object] = {}
        if api:
            if capture.attempts >= capture.maximum:
                raise capture.exhausted_error()
            capture.attempts += 1
            record = {
                "attempt": capture.attempts,
                "method": request.method,
                "endpoint": spotify._safe_endpoint(str(request.url)),
                "parameters": {
                    key: value
                    for key, value in request.url.params.items()
                    if key in {"market", "include_groups", "limit", "offset"}
                    and spotify._safe_parameter(key, value)
                },
            }
            capture.responses.append(record)
        try:
            response = original(transport, request)
            response.read()
        except httpx.HTTPError as error:
            if api:
                record["transport_error"] = type(error).__name__
            raise
        if api:
            try:
                body: object = response.json()
            except ValueError:
                body = {"body_omitted": "Response is not JSON."}
            if shapes.is_mapping(body):
                token = body.get("access_token")
                if isinstance(token, str) and token:
                    capture.secrets.add(token)
            record.update(
                {
                    "status": response.status_code,
                    "body": body,
                    "retry_after": response.headers.get("Retry-After"),
                }
            )
            if response.status_code == 429 and (
                capture.attempts >= capture.maximum
            ):
                response.close()
                raise capture.exhausted_error()
        return response

    with tempfile.TemporaryDirectory(prefix="ha-acceptance-") as directory:
        workspace = pathlib.Path(directory)
        if workspace.is_relative_to(_ROOT):
            raise domain.ApplicationError(
                "Acceptance workspace must be outside the source tree."
            )
        candidate_json = workspace / "albums.json"
        candidate_dashboard = workspace / "dashboard.yaml"
        getter_arguments = [
            args.artist_url,
            "--output",
            str(candidate_json),
            "--verbose",
            "--log-level",
            "INFO",
            "--album-limit",
            str(args.album_limit),
            "--rate-limit",
            str(args.rate_limit),
            "--min-delay",
            str(args.min_delay),
        ]
        if args.market is not None:
            getter_arguments.extend(["--market", args.market])
        creator_arguments = [
            str(candidate_json),
            "--output",
            str(candidate_dashboard),
            "--verbose",
            "--log-level",
            "INFO",
            "--sort",
            args.sort,
        ]
        diagnostics = io.StringIO()
        with (
            contextlib.chdir(workspace),
            contextlib.redirect_stdout(diagnostics),
            contextlib.redirect_stderr(diagnostics),
            unittest.mock.patch.object(
                httpx.HTTPTransport, "handle_request", handle
            ),
        ):
            code = getter.main(getter_arguments)
            if code == 0:
                code = creator.main(creator_arguments)
        if code == 0:
            collection_data: object = json.loads(
                candidate_json.read_text(encoding="utf-8")
            )
            content = candidate_dashboard.read_text(encoding="utf-8")
            sanitized: object = json.loads(
                capture.redact(
                    {
                        "collection": collection_data,
                        "responses": capture.responses,
                        "dashboard": content,
                    }
                )
            )
            if not shapes.is_mapping(sanitized) or (
                sanitized.get("dashboard") != content
                or sanitized.get("collection") != collection_data
            ):
                raise domain.ApplicationError(
                    "Collected data or dashboard contains a credential value; "
                    "not published."
                )
            files.publish(output, content, replace_existing=args.force)
        return code, diagnostics.getvalue()


def main(argv: Sequence[str] | None = None) -> int:
    """Run opt-in acceptance and return its exit code."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artist_url")
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "-f",
        dest="force",
        action="store_true",
        help="Overwrite an existing output file.",
    )
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--max-attempts", required=True, type=int)
    parser.add_argument("--allow-live", action="store_true")
    parser.add_argument("--market")
    parser.add_argument("--sort", choices=("date", "title"), default="date")
    parser.add_argument("--album-limit", type=int, default=50)
    parser.add_argument("--rate-limit", type=int, default=6)
    parser.add_argument("--min-delay", type=int, default=10)
    args = parser.parse_args(argv, namespace=_Arguments())
    if not args.allow_live:
        parser.error("Live requests require explicit --allow-live consent.")
    if args.max_attempts < 1:
        parser.error("--max-attempts must be a positive integer.")
    if not 1 <= args.album_limit <= 50:
        parser.error("--album-limit must be from 1 to 50.")
    if args.rate_limit < 1 or args.min_delay < 0:
        parser.error("--rate-limit must be positive; --min-delay must be >= 0.")
    package = pathlib.Path(spotify_dashboards.__file__).resolve()
    if package.is_relative_to(_ROOT):
        parser.error("Use a wheel-installed app, not the source-tree package.")
    output = pathlib.Path(args.output).expanduser().absolute()
    resolved_output = output.resolve()
    evidence = pathlib.Path(args.evidence).expanduser().resolve()
    if resolved_output == dashboard.template_path().resolve():
        parser.error("--output must not replace the packaged template.")
    if resolved_output == evidence or evidence in resolved_output.parents:
        parser.error("--output must be outside the evidence directory.")
    if evidence.is_relative_to(_ROOT):
        parser.error("Keep acceptance evidence outside the source tree.")
    try:
        files.check_output(str(output), force=args.force)
    except domain.ApplicationError as error:
        print(f"{error} No requests made.", file=sys.stderr)
        return 1
    capture = _Capture(args.max_attempts)
    try:
        evidence.mkdir(parents=True, exist_ok=False)
    except OSError:
        print(
            "Cannot create a new evidence directory; no requests made.",
            file=sys.stderr,
        )
        return 1
    code = 1
    diagnostics = ""
    try:
        code, diagnostics = _run(args, output, capture)
    except (OSError, domain.ApplicationError) as error:
        diagnostics = (
            str(error)
            if isinstance(error, domain.ApplicationError)
            else "Acceptance file operation failed. "
            "Output may have been published; check it before retrying."
        )
    except KeyboardInterrupt:
        diagnostics = "Acceptance interrupted; incomplete."
    statuses = [row.get("status") for row in capture.responses]
    last_status = statuses[-1] if statuses else None
    token_access = any(
        row.get("endpoint") == "accounts.spotify.com/api/token"
        and row.get("status") == 200
        for row in capture.responses
    )
    result = {
        "kind": "live",
        "source": "Opt-in installed-app HTTP acceptance command.",
        "captured_at": datetime.datetime.now(datetime.UTC).isoformat(),
        "status": "complete" if code == 0 else "incomplete",
        "max_attempts": capture.maximum,
        "attempts": capture.attempts,
        "budget_exhausted": capture.exhausted,
        "quota_blocked": code != 0 and last_status == 429,
        "quota_encountered": 429 in statuses,
        "checks": {
            "token_endpoint_succeeded": token_access,
            "album_access_succeeded": any(
                row.get("endpoint") != "accounts.spotify.com/api/token"
                and row.get("status") == 200
                for row in capture.responses
            ),
            "complete_catalogue_and_dashboard": code == 0,
        },
        "responses": capture.responses,
        "diagnostics": diagnostics,
    }
    try:
        (evidence / "result.json").write_text(
            capture.redact(result) + "\n", encoding="utf-8", newline="\n"
        )
    except OSError:
        print(
            "Could not save acceptance evidence. Output may be published.",
            file=sys.stderr,
        )
        return 1
    print(
        f"Acceptance {'complete' if code == 0 else 'incomplete'}: "
        f"{capture.attempts}/{capture.maximum} API attempts. "
        "See result.json in the selected evidence directory."
    )
    return 0 if code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
