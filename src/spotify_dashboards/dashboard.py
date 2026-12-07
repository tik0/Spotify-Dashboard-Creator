"""Create dashboard YAML from a validated template."""

from __future__ import annotations

import copy
import pathlib
import re
import urllib.parse
from typing import TypeGuard

import yaml

from spotify_dashboards import domain, shapes

_TEMPLATE_NAME = "HA_template_die-drei-Fragezeichen.yaml"
_SPOTIFY_ID = re.compile(r"^[A-Za-z0-9]{22}$")


def template_path() -> pathlib.Path:
    """Return the path of the template included in the package."""
    return pathlib.Path(__file__).resolve().with_name(_TEMPLATE_NAME)


def _has_album_link(card: dict[object, object]) -> bool:
    tap_action = card.get("tap_action")
    if not shapes.is_mapping(tap_action):
        return False
    album_url = tap_action.get("url_path")
    if not isinstance(album_url, str):
        return False
    parsed = urllib.parse.urlsplit(album_url)
    segments = [part for part in parsed.path.split("/") if part]
    return (
        parsed.scheme == "https"
        and parsed.hostname == "open.spotify.com"
        and len(segments) == 2
        and segments[0] == "album"
        and _SPOTIFY_ID.fullmatch(segments[1]) is not None
    )


def _is_album_picture(card: object) -> TypeGuard[dict[object, object]]:
    return (
        shapes.is_mapping(card)
        and card.get("type") == "picture"
        and _has_album_link(card)
    )


def _load_template_document(template: pathlib.Path) -> dict[object, object]:
    try:
        document: object = yaml.safe_load(template.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        raise domain.ApplicationError(
            "Could not read the dashboard template."
        ) from error
    if not shapes.is_mapping(document) or not shapes.is_list(
        document.get("views")
    ):
        raise domain.ApplicationError(
            "Dashboard template has an unsupported structure."
        )
    return document


def _album_section(
    document: dict[object, object],
) -> tuple[
    dict[object, object],
    list[dict[object, object]],
    dict[object, object],
]:
    album_sections: list[
        tuple[dict[object, object], list[dict[object, object]]]
    ] = []
    views = document.get("views")
    if not shapes.is_list(views):
        raise domain.ApplicationError(
            "Dashboard template has an unsupported structure."
        )
    for view in views:
        if not shapes.is_mapping(view):
            raise domain.ApplicationError(
                "Dashboard template has an unsupported structure."
            )
        sections = view.get("sections")
        if not shapes.is_list(sections):
            raise domain.ApplicationError(
                "Dashboard template has an unsupported structure."
            )
        for section in sections:
            if not shapes.is_mapping(section):
                raise domain.ApplicationError(
                    "Dashboard template has an unsupported structure."
                )
            cards = section.get("cards", [])
            if not shapes.is_list(cards):
                raise domain.ApplicationError(
                    "Dashboard template has an unsupported structure."
                )
            album_cards = [card for card in cards if _is_album_picture(card)]
            if album_cards:
                album_sections.append((section, album_cards))

    if len(album_sections) != 1 or album_sections[0][0].get("type") != "grid":
        raise domain.ApplicationError(
            "Dashboard template must contain exactly one grid "
            "with Spotify album picture cards."
        )
    section, album_cards = album_sections[0]
    blueprint = album_cards[0]
    image = blueprint.get("image")
    tap_action = blueprint.get("tap_action")
    if (
        not shapes.is_mapping(image)
        or not isinstance(image.get("media_content_id"), str)
        or not shapes.is_mapping(tap_action)
        or not isinstance(tap_action.get("url_path"), str)
    ):
        raise domain.ApplicationError(
            "Dashboard template picture card is missing image "
            "or tap-action configuration."
        )
    return section, album_cards, blueprint


def validate_template(template: pathlib.Path) -> None:
    """Check that the template has one usable album-card grid.

    Args:
        template: YAML template file.

    Raises:
        ApplicationError: The template cannot be read or is invalid.
    """
    _album_section(_load_template_document(template))


def render_dashboard(template: pathlib.Path, albums: list[domain.Album]) -> str:
    """Create dashboard YAML without changing the template file.

    Args:
        template: YAML template file.
        albums: Albums in the required card order.

    Returns:
        YAML with new album cards and unchanged non-album settings.

    Raises:
        ApplicationError: The template cannot be read or is invalid.
    """
    document = _load_template_document(template)
    section, album_cards, blueprint = _album_section(document)
    original_cards = section["cards"]
    if not shapes.is_list(original_cards):
        raise domain.ApplicationError(
            "Dashboard template has an unsupported structure."
        )
    generated: list[dict[object, object]] = []
    for album in albums:
        card = copy.deepcopy(blueprint)
        image = card.get("image")
        tap_action = card.get("tap_action")
        if not shapes.is_mapping(image) or not shapes.is_mapping(tap_action):
            raise domain.ApplicationError(
                "Dashboard template picture card is missing image "
                "or tap-action configuration."
            )
        tap_action["url_path"] = (
            f"https://open.spotify.com/album/{album.spotify_id}"
        )
        if album.cover_url is None:
            text_card: dict[object, object] = {
                "type": "button",
                "name": album.title,
                "show_icon": False,
                "show_name": True,
                "tap_action": copy.deepcopy(tap_action),
            }
            if "grid_options" in card:
                text_card["grid_options"] = copy.deepcopy(card["grid_options"])
            card = text_card
        else:
            image["media_content_id"] = album.cover_url
            card["alt_text"] = album.title
        generated.append(card)

    new_cards: list[object] = []
    inserted = False
    for original_card in original_cards:
        if original_card in album_cards:
            if not inserted:
                new_cards.extend(generated)
                inserted = True
        else:
            new_cards.append(original_card)
    section["cards"] = new_cards
    return yaml.safe_dump(
        document,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
