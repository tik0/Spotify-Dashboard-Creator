"""Format creator run summaries."""

from __future__ import annotations

import datetime

from spotify_dashboards import domain


def _cell(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").strip()


def render_run_report(outcome: domain.RunOutcome) -> str:
    """Format published album counts and omissions for a completed run."""
    if not outcome.albums:
        status = "Published empty result"
    elif outcome.omissions:
        status = "Published with omissions"
    else:
        status = "Published"
    lines = [
        "RUN SUMMARY",
        "===========",
        "",
        f"Artist: Spotify artist ID {outcome.artist_id}",
        f"Run time (UTC): {outcome.run_at.isoformat()}",
        f"Status: {status}",
        "Dashboard published: yes",
        f"Albums written: {len(outcome.albums)}",
        f"Omitted: {len(outcome.omissions)}",
        "",
        "Written albums",
        *(
            f"{_cell(album.spotify_id)} | {_cell(album.title)}"
            for album in outcome.albums
        ),
        "",
        "Omitted albums",
    ]
    lines.extend(
        f"{_cell(omission.spotify_id or 'unknown')} | "
        f"{_cell(omission.title or 'Unknown album')} | "
        f"{_cell(omission.reason)}"
        for omission in outcome.omissions
    )
    if not outcome.omissions:
        lines.append("(none)")
    return "\n".join(lines) + "\n"


def render_failure_report(
    run_at: datetime.datetime,
    *,
    error: str,
) -> str:
    """Format a failed creation."""
    return "\n".join(
        [
            "RUN SUMMARY",
            "===========",
            "",
            f"Run time (UTC): {run_at.isoformat()}",
            "Status: Failed; no dashboard was published",
            f"Error: {_cell(error)}",
            "",
        ]
    )
