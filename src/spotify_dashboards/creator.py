"""Create a Home Assistant dashboard from a Spotify album JSON file."""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import importlib.metadata
import pathlib
import re
import sys
import urllib.parse
from collections.abc import Sequence

import pycountry
from loguru import logger

from spotify_dashboards import (
    collection,
    dashboard,
    diagnostics,
    domain,
    files,
    reporting,
    shapes,
)

_SPOTIFY_ID = re.compile(r"^[A-Za-z0-9]{22}$")


class _Arguments(argparse.Namespace):
    """Store the values set by the creator argument parser."""

    albums_json: str
    output: str
    force: bool
    template: str | None
    sort: str
    reverse: bool
    min_cover_width: int
    min_cover_height: int
    if_missing_cover: str
    verbose: bool
    log_dir: str | None
    log_level: str


def _release_date(value: object, precision: object) -> datetime.date:
    if not isinstance(value, str) or not isinstance(precision, str):
        raise TypeError("Missing release date.")
    formats = {"year": "%Y", "month": "%Y-%m", "day": "%Y-%m-%d"}
    date_format = formats.get(precision)
    if date_format is None:
        raise ValueError("Unsupported release date precision.")
    parsed = datetime.datetime.strptime(value, date_format).date()
    if precision == "year":
        return datetime.date(parsed.year, 1, 1)
    if precision == "month":
        return datetime.date(parsed.year, parsed.month, 1)
    return parsed


def _valid_album(item: object) -> domain.Album:
    if not shapes.is_mapping(item):
        raise TypeError("Invalid album record.")
    album_id = item.get("id")
    title = item.get("name")
    if not isinstance(album_id, str) or not _SPOTIFY_ID.fullmatch(album_id):
        raise ValueError("Invalid Spotify album ID.")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Missing album title.")
    if item.get("album_type") not in (None, "album"):
        raise ValueError("Not an album in the Albums category.")
    images = item.get("images")
    candidates: list[domain.CoverCandidate] = []
    for image in images if shapes.is_list(images) else []:
        if not shapes.is_mapping(image):
            continue
        image_url = image.get("url")
        if not isinstance(image_url, str):
            continue
        cover = urllib.parse.urlsplit(image_url)
        if (
            cover.scheme == "https"
            and cover.hostname == "i.scdn.co"
            and cover.path
        ):
            width = image.get("width")
            height = image.get("height")
            candidates.append(
                domain.CoverCandidate(
                    url=image_url,
                    width=width
                    if isinstance(width, int)
                    and not isinstance(width, bool)
                    and width > 0
                    else None,
                    height=height
                    if isinstance(height, int)
                    and not isinstance(height, bool)
                    and height > 0
                    else None,
                )
            )
    return domain.Album(
        spotify_id=album_id,
        title=title,
        release_date=_release_date(
            item.get("release_date"), item.get("release_date_precision")
        ),
        cover_url=None,
        cover_candidates=tuple(candidates),
    )


def _ordered_unique_albums(
    items: list[object], *, sort_mode: str, market: str | None, reverse: bool
) -> tuple[list[domain.Album], list[domain.Omission]]:
    albums_by_id: dict[str, domain.Album] = {}
    omissions: list[domain.Omission] = []
    for item in items:
        try:
            album = _valid_album(item)
        except (TypeError, ValueError) as error:
            message = str(error)
            if message == "Not an album in the Albums category.":
                continue
            spotify_id = item.get("id") if shapes.is_mapping(item) else None
            title = item.get("name") if shapes.is_mapping(item) else None
            omissions.append(
                domain.Omission(
                    spotify_id=spotify_id
                    if isinstance(spotify_id, str)
                    else None,
                    title=title if isinstance(title, str) else None,
                    reason=message,
                )
            )
            continue
        if market is not None and shapes.is_mapping(item):
            restrictions = item.get("restrictions")
            markets = item.get("available_markets")
            if (
                shapes.is_mapping(restrictions) and restrictions.get("reason")
            ) or (shapes.is_list(markets) and market not in markets):
                omissions.append(
                    domain.Omission(
                        spotify_id=album.spotify_id,
                        title=album.title,
                        reason=f"album is not available in {market}",
                    )
                )
                continue
        albums_by_id.setdefault(album.spotify_id, album)
    if sort_mode == "title":
        albums = sorted(
            albums_by_id.values(), key=lambda album: album.spotify_id
        )
        albums.sort(key=lambda album: album.title, reverse=not reverse)
    else:
        albums = sorted(
            albums_by_id.values(),
            key=lambda album: (
                album.release_date.toordinal()
                if reverse
                else -album.release_date.toordinal(),
                album.spotify_id,
            ),
        )
    return albums, omissions


def _cover_area(candidate: domain.CoverCandidate) -> int:
    if candidate.width is None or candidate.height is None:
        return 0
    return candidate.width * candidate.height


def _meets_cover_minimum(
    candidate: domain.CoverCandidate, min_width: int, min_height: int
) -> bool:
    return (
        candidate.width is not None
        and candidate.height is not None
        and candidate.width >= min_width
        and candidate.height >= min_height
    )


def _select_cover(
    album: domain.Album, *, min_width: int, min_height: int
) -> str | None:
    candidates = [
        candidate
        for candidate in album.cover_candidates
        if _meets_cover_minimum(candidate, min_width, min_height)
    ]
    candidates.sort(key=_cover_area)
    below_minimum = [
        candidate
        for candidate in album.cover_candidates
        if not _meets_cover_minimum(candidate, min_width, min_height)
        and candidate.width is not None
        and candidate.height is not None
    ]
    below_minimum.sort(key=_cover_area, reverse=True)
    unknown_dimensions = [
        candidate
        for candidate in album.cover_candidates
        if candidate.width is None or candidate.height is None
    ]
    ordered = (*candidates, *below_minimum, *unknown_dimensions)
    return ordered[0].url if ordered else None


def _min_cover_dimension(value: str) -> int:
    try:
        dimension = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "Minimum cover dimension must be a positive integer in pixels."
        ) from error
    if dimension <= 0:
        raise argparse.ArgumentTypeError(
            "Minimum cover dimension must be a positive integer in pixels."
        )
    return dimension


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ha-dashboard-creator",
        description=(
            "Create a Home Assistant dashboard offline from a Spotify "
            "album JSON file."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {importlib.metadata.version('spotify-dashboards')}",
        help="Show the installed application version and exit.",
    )
    parser.add_argument(
        "albums_json", metavar="ALBUMS_JSON", help="Spotify album JSON file."
    )
    parser.add_argument(
        "--output",
        required=True,
        metavar="PATH",
        help="Write this dashboard file. Use -f to overwrite.",
    )
    parser.add_argument(
        "-f",
        dest="force",
        action="store_true",
        help="Overwrite an existing output file without reading it.",
    )
    parser.add_argument(
        "--template",
        metavar="PATH",
        help="Use a custom YAML template. Default: the supplied template.",
    )
    parser.add_argument(
        "--if-missing-cover",
        choices=("skip", "text", "error"),
        default="text",
        help=(
            "If no cover is recorded: skip the card, use linked text, "
            "or stop with an error. Default: text."
        ),
    )
    parser.add_argument(
        "--min-cover-width",
        type=_min_cover_dimension,
        default=300,
        metavar="PIXELS",
        help="Minimum cover width in pixels (default: 300).",
    )
    parser.add_argument(
        "--min-cover-height",
        type=_min_cover_dimension,
        default=300,
        metavar="PIXELS",
        help="Minimum cover height in pixels (default: 300).",
    )
    parser.add_argument(
        "--sort",
        choices=("date", "title"),
        default="date",
        help="Sort by date or title descending. Default: date.",
    )
    parser.add_argument(
        "-r",
        dest="reverse",
        action="store_true",
        help="Sort ascending, not descending. Equal values keep ID order.",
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


def _create(args: _Arguments) -> domain.RunOutcome:
    run_at = datetime.datetime.now(datetime.UTC)
    source_path = pathlib.Path(args.albums_json).expanduser().resolve()
    output = pathlib.Path(args.output)
    document = collection.load_collection(source_path)
    source = document.get("source")
    albums_data = document.get("albums")
    if not shapes.is_mapping(source) or not shapes.is_list(albums_data):
        raise domain.ApplicationError(
            "Spotify album JSON does not match the data contract."
        )
    market_value = source.get("market")
    market: str | None = None
    if isinstance(market_value, str):
        market = market_value.upper()
        if len(market) != 2 or pycountry.countries.get(alpha_2=market) is None:
            raise domain.ApplicationError(
                "Spotify album JSON contains an invalid market code."
            )
    artist_id = source.get("artist_id")
    if not isinstance(artist_id, str):
        raise domain.ApplicationError(
            "Spotify album JSON does not identify an artist."
        )

    default_template = dashboard.template_path()
    selected_template = (
        pathlib.Path(args.template).expanduser().resolve()
        if args.template is not None
        else default_template.resolve()
    )
    if output.resolve() in {default_template.resolve(), selected_template}:
        raise domain.ApplicationError(
            "Output path must not overwrite the dashboard template."
        )
    dashboard.validate_template(selected_template)
    albums, omissions = _ordered_unique_albums(
        albums_data, sort_mode=args.sort, market=market, reverse=args.reverse
    )
    accepted: list[domain.Album] = []
    for album in albums:
        logger.trace(
            "Selecting cover from collection for album {}", album.spotify_id
        )
        cover_url = _select_cover(
            album,
            min_width=args.min_cover_width,
            min_height=args.min_cover_height,
        )
        if cover_url is not None:
            accepted.append(dataclasses.replace(album, cover_url=cover_url))
            continue
        message = (
            f"Album {album.spotify_id}: no usable cover URL is in the JSON "
            f"data. Cover policy: {args.if_missing_cover}."
        )
        if args.if_missing_cover == "error":
            raise domain.ApplicationError(message)
        logger.warning("{}", message)
        print(f"Warning: {message}", file=sys.stderr)
        if args.if_missing_cover == "text":
            accepted.append(album)
        else:
            omissions.append(
                domain.Omission(
                    spotify_id=album.spotify_id,
                    title=album.title,
                    reason="no usable cover URL is in the JSON data",
                )
            )
    for omission in omissions:
        identifier = omission.spotify_id or "unknown"
        logger.warning("Omitted album {}: {}", identifier, omission.reason)
        print(
            f"Omitted album {identifier}: {omission.reason}.",
            file=sys.stderr,
        )

    dashboard_yaml = dashboard.render_dashboard(selected_template, accepted)
    files.publish(
        output,
        dashboard_yaml,
        replace_existing=args.force,
    )
    logger.success(
        "Dashboard published: artist={} accepted={} omitted={} output={}",
        artist_id,
        len(accepted),
        len(omissions),
        output,
    )
    return domain.RunOutcome(
        artist_id=artist_id,
        run_at=run_at,
        albums=tuple(accepted),
        omissions=tuple(omissions),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the dashboard creator and return its exit code."""
    parser = _parser()
    args = parser.parse_args(argv, namespace=_Arguments())
    try:
        args.output = str(files.check_output(args.output, force=args.force))
        with diagnostics.diagnostic_logging(
            verbose=args.verbose,
            directory=args.log_dir,
            level=args.log_level,
            tool_name="ha-dashboard-creator",
        ):
            try:
                outcome = _create(args)
            except (domain.ApplicationError, OSError) as error:
                logger.critical("Dashboard creation aborted: {}", str(error))
                print(str(error), file=sys.stderr)
                run_at = datetime.datetime.now(datetime.UTC)
                diagnostics.log_summary(
                    reporting.render_failure_report(run_at, error=str(error))
                )
                return 1
            diagnostics.log_summary(reporting.render_run_report(outcome))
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
