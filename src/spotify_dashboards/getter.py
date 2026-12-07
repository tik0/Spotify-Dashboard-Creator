"""Collect Spotify artist albums into the shared JSON data contract."""

from __future__ import annotations

import argparse
import datetime
import importlib.metadata
import os
import pathlib
import re
import ssl
import sys
import urllib.parse
from collections.abc import Sequence

import httpx
import pycountry
from loguru import logger

from spotify_dashboards import (
    authentication,
    collection,
    diagnostics,
    domain,
    files,
    spotify,
)

_SPOTIFY_ID = re.compile(r"^[A-Za-z0-9]{22}$")
_REQUEST_TIMEOUT = 20.0


class _Arguments(argparse.Namespace):
    """Store the values set by the getter argument parser."""

    artist_url: str
    output: str
    force: bool
    market: str | None
    album_limit: int
    rate_limit: int
    min_delay: int
    client_id: str | None
    client_secret: str | None
    access_token: str | None
    ignore_certificate_errors: bool
    verbose: bool
    log_dir: str | None
    log_level: str


def _artist_id_from_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    try:
        port = parsed.port
    except ValueError as error:
        raise domain.ApplicationError(
            "ARTIST_URL must be an HTTPS Spotify artist URL."
        ) from error
    if (
        parsed.scheme != "https"
        or parsed.hostname != "open.spotify.com"
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
    ):
        raise domain.ApplicationError(
            "ARTIST_URL must be an HTTPS Spotify artist URL."
        )

    segments = [segment for segment in parsed.path.split("/") if segment]
    if len(segments) == 3 and re.fullmatch(
        r"intl-[a-z]{2}(?:-[a-z]{2})?", segments[0]
    ):
        segments = segments[1:]
    if len(segments) != 2 or segments[0] != "artist":
        raise domain.ApplicationError(
            "ARTIST_URL must identify a Spotify artist."
        )
    if not _SPOTIFY_ID.fullmatch(segments[1]):
        raise domain.ApplicationError(
            "ARTIST_URL contains an invalid Spotify artist ID."
        )
    return segments[1]


def _normalize_market(value: str) -> str:
    market = value.upper()
    if len(market) != 2 or pycountry.countries.get(alpha_2=market) is None:
        raise domain.ApplicationError(
            "Invalid market code; use an assigned ISO 3166-1 alpha-2 code."
        )
    return market


def _page_limit(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Page limit must be an integer from 1 to 50."
        ) from error
    if not 1 <= limit <= 50:
        raise argparse.ArgumentTypeError(
            "Page limit must be an integer from 1 to 50."
        )
    return limit


def _rate_limit(value: str) -> int:
    try:
        limit = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Rate limit must be a positive integer."
        ) from error
    if limit < 1:
        raise argparse.ArgumentTypeError(
            "Rate limit must be a positive integer."
        )
    return limit


def _min_delay(value: str) -> int:
    try:
        delay = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Minimum delay must be a non-negative integer in milliseconds."
        ) from error
    if delay < 0:
        raise argparse.ArgumentTypeError(
            "Minimum delay must be a non-negative integer in milliseconds."
        )
    return delay


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="spotify-getter",
        description=(
            "Collect all albums from a Spotify artist into one JSON file."
        ),
        epilog=(
            "Use SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET for credentials. "
            "Use HTTPS_PROXY, ALL_PROXY and NO_PROXY for proxy settings "
            "(lowercase names are also accepted). "
            "Spotify development-mode access requires the app owner "
            "to have Premium."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {importlib.metadata.version('spotify-dashboards')}",
        help="Show the installed application version and exit.",
    )
    parser.add_argument(
        "artist_url", metavar="ARTIST_URL", help="HTTPS Spotify artist URL."
    )
    parser.add_argument(
        "--output",
        required=True,
        metavar="PATH",
        help="Write this Spotify album JSON file. Use -f to overwrite.",
    )
    parser.add_argument(
        "-f",
        dest="force",
        action="store_true",
        help="Overwrite an existing output file without reading it.",
    )
    parser.add_argument(
        "--market",
        metavar="CODE",
        help="Select albums for this ISO country code. Default: no market.",
    )
    parser.add_argument(
        "--album-limit",
        type=_page_limit,
        default=50,
        metavar="N",
        help="Album items per API page (1-50, default: 50). Read all pages.",
    )
    parser.add_argument(
        "--rate-limit",
        type=_rate_limit,
        default=6,
        metavar="N",
        help=(
            "API attempts per rolling 30 seconds. "
            "Use a positive integer (default: 6)."
        ),
    )
    parser.add_argument(
        "--min-delay",
        type=_min_delay,
        default=10,
        metavar="MS",
        help=(
            "Sleep before each API attempt in milliseconds. "
            "Use an integer >= 0 (default: 10)."
        ),
    )
    parser.add_argument(
        "--client-id", metavar="ID", help="Spotify developer app client ID."
    )
    parser.add_argument(
        "--client-secret",
        metavar="SECRET",
        help="Spotify Client Secret. Prefer SPOTIFY_CLIENT_SECRET.",
    )
    parser.add_argument(
        "--access-token",
        metavar="TOKEN",
        help="Existing app-only token. Replaces developer credentials.",
    )
    parser.add_argument(
        "--ignore-certificate-errors",
        action="store_true",
        help=(
            "Disable server certificate verification for this run. "
            "Unsafe: credentials can be intercepted. Default: off."
        ),
    )
    parser.add_argument(
        "--log-dir",
        metavar="DIR",
        help="Save logs in a timestamped .log file.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Write logs to stdout.",
    )
    parser.add_argument(
        "--log-level",
        type=str.upper,
        choices=diagnostics.LOG_LEVELS,
        default="INFO",
        help="Minimum log level (default: INFO). Use --verbose or --log-dir.",
    )
    return parser


def _http_setup_error(error: Exception, *, category: str) -> str:
    """Describe client setup failures without copying private error text."""
    reason = "invalid configuration value"
    if isinstance(error, httpx.InvalidURL):
        category = "proxy configuration"
        reason = "invalid proxy or bypass URL"
        if str(error).startswith("Invalid port:"):
            reason = "invalid URL port"
    elif isinstance(error, ssl.SSLError):
        category = "TLS certificate configuration"
        reason = "SSL context setup failed"
    elif isinstance(error, UnicodeError):
        reason = "unsupported character encoding"
    elif isinstance(error, OSError):
        reason = "operating-system setup failure"
        if isinstance(error, FileNotFoundError):
            reason = "file or directory not found"
        elif isinstance(error, PermissionError):
            reason = "permission denied"
    elif str(error).startswith("Unknown scheme for proxy URL"):
        category = "proxy configuration"
        reason = "unsupported proxy scheme"
    variables = (
        "HTTPS_PROXY",
        "https_proxy",
        "HTTP_PROXY",
        "http_proxy",
        "ALL_PROXY",
        "all_proxy",
        "NO_PROXY",
        "no_proxy",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    )
    configured = ", ".join(name for name in variables if name in os.environ)
    return (
        f"HTTP client setup failed: {category}; {reason} "
        f"({type(error).__name__}). "
        "No HTTP request was sent; Spotify credentials were not checked. "
        f"Configured environment variables (values omitted): "
        f"{configured or 'none'}. "
        "Check proxy URL syntax, percent-encoded credentials, and CA file "
        "settings. Certificate bypass does not fix invalid proxy settings."
    )


def _collect(args: _Arguments) -> None:
    collected_at = datetime.datetime.now(datetime.UTC)
    artist_id = _artist_id_from_url(args.artist_url)
    market = _normalize_market(args.market) if args.market is not None else None
    output = pathlib.Path(args.output)
    auth = authentication.resolve_authentication(
        access_token_argument=args.access_token,
        client_id_argument=args.client_id,
        client_secret_argument=args.client_secret,
    )
    logger.info(
        "Collecting Spotify albums: artist={} market={}",
        artist_id,
        market or "unfiltered",
    )
    logger.info(
        "Spotify request rate limit: {} requests per rolling 30 seconds",
        args.rate_limit,
    )
    logger.info("Spotify minimum pre-request delay: {}ms", args.min_delay)

    if args.ignore_certificate_errors:
        warning = (
            "TLS certificate verification is disabled for this run. "
            "Spotify credentials and data can be intercepted."
        )
        logger.warning(warning)
        print(f"Warning: {warning}", file=sys.stderr)
    setup_stage = "TLS certificate configuration"
    try:
        ssl_context = httpx.create_ssl_context(
            verify=not args.ignore_certificate_errors, trust_env=True
        )
        setup_stage = "HTTP client configuration"
        http_client = httpx.Client(
            timeout=_REQUEST_TIMEOUT,
            follow_redirects=False,
            trust_env=True,
            verify=ssl_context,
        )
    except (ValueError, OSError, httpx.InvalidURL) as error:
        raise domain.ApplicationError(
            _http_setup_error(error, category=setup_stage)
        ) from error
    with http_client as http:
        spotify_client = spotify.SpotifyClient(
            http, rate_limit=args.rate_limit, min_delay=args.min_delay
        )
        albums = spotify_client.artist_albums(
            artist_id,
            access_token=auth.access_token,
            client_id=auth.client_id,
            client_secret=auth.client_secret,
            market=market,
            limit=args.album_limit,
        )

    document = collection.build_collection(
        albums,
        artist_id=artist_id,
        market=market,
        page_size=args.album_limit,
        collected_at=collected_at,
    )
    files.publish(
        output,
        collection.serialize_collection(document),
        replace_existing=args.force,
    )
    logger.success(
        "Spotify album collection published: artist={} albums={} output={}",
        artist_id,
        len(albums),
        output,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Spotify getter and return its exit code."""
    parser = _parser()
    args = parser.parse_args(argv, namespace=_Arguments())
    try:
        args.output = str(files.check_output(args.output, force=args.force))
        with diagnostics.diagnostic_logging(
            verbose=args.verbose,
            directory=args.log_dir,
            level=args.log_level,
            tool_name="spotify-getter",
        ):
            try:
                _collect(args)
            except (domain.ApplicationError, spotify.SpotifyError) as error:
                logger.critical("Collection aborted: {}", str(error))
                print(str(error), file=sys.stderr)
                return 1
    except (domain.ApplicationError, OSError) as error:
        message = (
            str(error)
            if isinstance(error, domain.ApplicationError)
            else "Diagnostic logging failed; check the log destination."
        )
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
