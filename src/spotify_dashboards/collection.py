"""Read and validate the shared Spotify album collection contract."""

from __future__ import annotations

import datetime
import json
import pathlib

import jsonschema

from spotify_dashboards import domain

_SCHEMA_PATH = pathlib.Path(__file__).with_name("spotify-albums.schema.json")


def build_collection(
    albums: list[object],
    *,
    artist_id: str,
    market: str | None,
    page_size: int,
    collected_at: datetime.datetime,
) -> dict[str, object]:
    """Create the versioned collection envelope around Spotify album bodies."""
    collection: dict[str, object] = {
        "contract_version": 1,
        "source": {
            "provider": "spotify",
            "artist_id": artist_id,
            "market": market,
            "collected_at": collected_at.isoformat(),
            "page_size": page_size,
            "total": len(albums),
        },
        "albums": albums,
    }
    validate_collection(collection)
    return collection


def load_collection(path: pathlib.Path) -> dict[object, object]:
    """Read a collection JSON file and enforce its packaged JSON Schema."""
    try:
        collection: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise domain.ApplicationError(
            "Could not read the Spotify album JSON file."
        ) from error
    validate_collection(collection)
    if not isinstance(collection, dict):
        raise domain.ApplicationError(
            "Spotify album JSON does not match the data contract."
        )
    return collection


def serialize_collection(collection: dict[str, object]) -> str:
    """Validate and format a collection for UTF-8 JSON output."""
    validate_collection(collection)
    return json.dumps(collection, ensure_ascii=False, indent=2) + "\n"


def validate_collection(collection: object) -> None:
    """Raise an application error unless the value satisfies the contract."""
    try:
        schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise domain.ApplicationError(
            "Could not load the packaged Spotify album JSON schema."
        ) from error
    try:
        jsonschema.validate(
            collection,
            schema,
            format_checker=jsonschema.FormatChecker(),
        )
    except jsonschema.ValidationError as error:
        location = ".".join(str(part) for part in error.absolute_path)
        suffix = f" at {location}" if location else ""
        raise domain.ApplicationError(
            f"Spotify album JSON does not match the data contract{suffix}: "
            f"{error.message}"
        ) from error
    if isinstance(collection, dict):
        source = collection.get("source")
        albums = collection.get("albums")
        if (
            isinstance(source, dict)
            and isinstance(albums, list)
            and source.get("total") != len(albums)
        ):
            raise domain.ApplicationError(
                "Spotify album JSON does not match the data contract: "
                "source.total does not match the albums array."
            )


def validate_contract_schema() -> None:
    """Raise if the packaged contract schema is not itself a valid schema."""
    try:
        schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise domain.ApplicationError(
            "Could not load the packaged Spotify album JSON schema."
        ) from error
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as error:
        raise domain.ApplicationError(
            "The packaged Spotify album JSON schema is invalid."
        ) from error
