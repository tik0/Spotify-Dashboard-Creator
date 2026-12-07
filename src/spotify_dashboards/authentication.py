"""Select one Spotify authentication mode without exposing credentials."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Mapping

from spotify_dashboards import domain


@dataclasses.dataclass(frozen=True)
class Authentication:
    """Store the app-only token or the developer credential pair.

    Attributes:
        access_token: App-only token, or None for developer credentials.
        client_id: Developer Client ID, or None for token authentication.
        client_secret: Developer Client Secret, or None when a token is used.
    """

    access_token: str | None
    client_id: str | None
    client_secret: str | None


def resolve_authentication(
    *,
    access_token_argument: str | None,
    client_id_argument: str | None,
    client_secret_argument: str | None,
    environment: Mapping[str, str] | None = None,
) -> Authentication:
    """Select authentication inputs from CLI arguments or the environment.

    Args:
        access_token_argument: Explicit app-only token, if supplied.
        client_id_argument: Explicit developer Client ID, if supplied.
        client_secret_argument: Explicit developer Client Secret, if supplied.
        environment: Environment settings, or None for process settings.

    Returns:
        The selected authentication inputs.

    Raises:
        domain.ApplicationError: Inputs are missing or conflict.
    """
    explicit_token = access_token_argument is not None
    explicit_client = (
        client_id_argument is not None or client_secret_argument is not None
    )
    if explicit_token and explicit_client:
        raise domain.ApplicationError(
            "Choose one authentication mode: "
            "developer credentials or an app-only token."
        )
    if access_token_argument is not None:
        if not access_token_argument.strip():
            raise domain.ApplicationError(
                "The supplied authentication token cannot be empty."
            )
        return Authentication(access_token_argument, None, None)
    if explicit_client:
        if not client_id_argument or not client_secret_argument:
            raise domain.ApplicationError(
                "Explicit developer authentication requires both --client-id "
                "and --client-secret. Supply both options. "
                "Environment settings cannot complete the pair."
            )
        return Authentication(None, client_id_argument, client_secret_argument)

    if environment is None:
        environment = os.environ
    access_token = environment.get("SPOTIFY_ACCESS_TOKEN", "").strip()
    client_id = environment.get("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = environment.get("SPOTIFY_CLIENT_SECRET", "").strip()
    has_client_configuration = bool(client_id or client_secret)
    if access_token and has_client_configuration:
        raise domain.ApplicationError(
            "Both authentication modes are configured in the environment. "
            "Choose one."
        )
    if access_token:
        return Authentication(access_token, None, None)
    if has_client_configuration:
        if not client_id or not client_secret:
            raise domain.ApplicationError(
                "Environment developer authentication requires both "
                "SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET."
            )
        return Authentication(None, client_id, client_secret)
    raise domain.ApplicationError(
        "Provide developer credentials or an app-only token. "
        "Use CLI arguments or environment variables."
    )
