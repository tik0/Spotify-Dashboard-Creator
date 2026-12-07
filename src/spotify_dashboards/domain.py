"""Store album data and run results."""

from __future__ import annotations

import dataclasses
import datetime


class ApplicationError(Exception):
    """Report a failure that the CLI can show without private details."""


@dataclasses.dataclass(frozen=True)
class CoverCandidate:
    """Store a Spotify cover URL and its reported dimensions."""

    url: str
    width: int | None
    height: int | None


@dataclasses.dataclass(frozen=True)
class Album:
    """Store a valid Spotify album and its current cover candidates.

    Attributes:
        spotify_id: Spotify album ID.
        title: Original Spotify album name.
        release_date: Date used for ordering, with reduced precision resolved.
        cover_url: Selected cover URL, or None for a text-only card.
        cover_candidates: Current Spotify cover URLs and reported dimensions.
    """

    spotify_id: str
    title: str
    release_date: datetime.date
    cover_url: str | None
    cover_candidates: tuple[CoverCandidate, ...]


@dataclasses.dataclass(frozen=True)
class Omission:
    """Record why an album was excluded.

    Attributes:
        spotify_id: Album ID, if available.
        title: Original album name, if available.
        reason: Safe text that explains the exclusion.
    """

    spotify_id: str | None
    title: str | None
    reason: str


@dataclasses.dataclass(frozen=True)
class RunOutcome:
    """Store the written albums and omissions for one creator run.

    Attributes:
        artist_id: Spotify artist ID.
        run_at: Run start time in UTC.
        albums: Albums written to the dashboard, in card order.
        omissions: Albums excluded from the dashboard.
    """

    artist_id: str
    run_at: datetime.datetime
    albums: tuple[Album, ...]
    omissions: tuple[Omission, ...]
