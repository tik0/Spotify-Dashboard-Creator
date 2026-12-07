"""Read Spotify API data with request limits, retries and safe logs."""

from __future__ import annotations

import collections
import json
import re
import time
from collections.abc import Mapping

import httpx
from loguru import logger

from spotify_dashboards import shapes

_monotonic = time.monotonic
_sleep = time.sleep


class SpotifyError(Exception):
    """Report an API failure without exposing private request data."""


class AuthenticationError(SpotifyError):
    """Report rejected or incomplete Spotify authentication."""


class SpotifyClient:
    """Share authentication and request timing for one sequential run."""

    def __init__(
        self, http: httpx.Client, *, rate_limit: int = 6, min_delay: int = 10
    ) -> None:
        """Set the HTTP client and request timing limits.

        Args:
            http: HTTP client owned by the caller.
            rate_limit: Maximum attempts in a rolling 30-second window.
            min_delay: Sleep time before each attempt, in milliseconds.

        Raises:
            ValueError: A timing limit is invalid.
        """
        if rate_limit < 1:
            raise ValueError("Rate limit must be a positive integer.")
        if min_delay < 0:
            raise ValueError("Minimum delay must be a non-negative integer.")
        self._http = http
        self._token: str | None = None
        self._secrets: set[str] = set()
        self._rate_limit = rate_limit
        self._min_delay = min_delay
        self._request_times: collections.deque[float] = collections.deque()

    def _wait_for_request_slot(self, context: str) -> None:
        while True:
            now = _monotonic()
            while self._request_times and now - self._request_times[0] >= 30:
                self._request_times.popleft()
            if len(self._request_times) < self._rate_limit:
                self._request_times.append(now)
                return
            delay = 30 - (now - self._request_times[0])
            logger.info(
                "Spotify local rate limit: {} limit={}/30s; waiting {:.3f}s",
                context,
                self._rate_limit,
                delay,
            )
            try:
                _sleep(delay)
            except (OverflowError, OSError) as error:
                raise SpotifyError(
                    f"Could not wait for a Spotify request slot: {context}."
                ) from error

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
        data: Mapping[str, str] | None = None,
        auth: tuple[str, str] | None = None,
    ) -> dict[object, object]:
        endpoint = _safe_endpoint(url)
        context = f"{method} {endpoint}"
        request_url = httpx.URL(url)
        if params is not None:
            request_url = request_url.copy_merge_params(params)
        parameters = {
            key: request_url.params[key]
            for key in ("market", "include_groups", "limit", "offset")
            if key in request_url.params
            and _safe_parameter(key, request_url.params[key])
        }
        retries = 0
        while True:
            logger.debug(
                "Spotify request: {} parameters={}", context, parameters
            )
            logger.trace(
                "Spotify pre-request delay: {} delay={}ms",
                context,
                self._min_delay,
            )
            try:
                _sleep(self._min_delay / 1000)
            except (OverflowError, OSError) as error:
                raise SpotifyError(
                    f"Could not wait for Spotify minimum delay: {context}."
                ) from error
            self._wait_for_request_slot(context)
            started = time.perf_counter()
            try:
                response = self._http.request(
                    method,
                    url,
                    params=params,
                    headers=headers,
                    data=data,
                    auth=auth,
                )
            except httpx.HTTPError as error:
                logger.error(
                    "Spotify request failed: {} transport={}",
                    context,
                    type(error).__name__,
                )
                if isinstance(error, httpx.ProxyError):
                    status_match = re.match(
                        r"^([1-5][0-9]{2})(?:\s|$)", str(error)
                    )
                    status = status_match[1] if status_match else None
                    if status == "407":
                        detail = (
                            "The HTTP proxy requires authentication "
                            "(HTTP 407). "
                            "Check proxy credentials or ask your network "
                            "administrator about the required authentication."
                        )
                    else:
                        detail = (
                            "The HTTP proxy could not establish an HTTPS "
                            "tunnel. Check HTTPS_PROXY, ALL_PROXY and NO_PROXY "
                            "(including lowercase names), proxy authentication "
                            "and permission to connect to Spotify on port 443."
                        )
                        if status is not None:
                            detail += f" Proxy response: HTTP {status}."
                    raise SpotifyError(
                        f"{detail} Request: {context}."
                    ) from error
                raise SpotifyError(
                    f"A Spotify request could not be completed: {context}."
                ) from error
            logger.info(
                "Spotify response: {} HTTP {} elapsed={:.3f}s",
                context,
                response.status_code,
                time.perf_counter() - started,
            )
            try:
                body: object = response.json()
            except ValueError as error:
                logger.trace(
                    "Spotify response body is not valid JSON; omitted: {}",
                    context,
                )
                if response.is_success:
                    raise SpotifyError(
                        f"Spotify returned an invalid response: {context}."
                    ) from error
                body = None
            else:
                logger.opt(lazy=True).trace(
                    "Spotify response JSON: {} HTTP {} body={}",
                    lambda: context,
                    lambda response=response: response.status_code,
                    lambda body=body: _redacted_json(body, self._secrets),
                )
            if response.status_code != 429:
                break
            retry_after = response.headers.get("Retry-After", "").strip()
            if (
                not retry_after
                or not retry_after.isascii()
                or not retry_after.isdecimal()
            ):
                raise SpotifyError(
                    "Spotify returned HTTP 429 with a missing "
                    "or invalid Retry-After "
                    f"header: {context}."
                )
            try:
                delay = int(retry_after)
            except ValueError as error:
                raise SpotifyError(
                    "Spotify returned HTTP 429 with an unsupported Retry-After "
                    f"duration: {context}."
                ) from error
            retries += 1
            logger.warning(
                "Spotify rate limited: {} HTTP 429 Retry-After={}s; "
                "waiting before retry {}",
                context,
                delay,
                retries,
            )
            try:
                _sleep(delay)
            except (OverflowError, OSError) as error:
                raise SpotifyError(
                    "Could not wait for Spotify Retry-After duration: "
                    f"{context}."
                ) from error
            logger.debug(
                "Spotify retrying identical request: {} retry={}",
                context,
                retries,
            )
        if response.status_code in {401, 403}:
            logger.error(
                "Spotify authentication failed: {} HTTP {}",
                context,
                response.status_code,
            )
            raise AuthenticationError(
                f"Spotify authentication failed: {context} "
                f"HTTP {response.status_code}."
            )
        if not response.is_success:
            logger.error(
                "Spotify request rejected: {} HTTP {}",
                context,
                response.status_code,
            )
            error_body = body.get("error") if shapes.is_mapping(body) else None
            if (
                response.status_code == 400
                and method == "GET"
                and request_url.host == "api.spotify.com"
                and re.fullmatch(
                    r"/v1/artists/[A-Za-z0-9]{22}/albums", request_url.path
                )
                and shapes.is_mapping(error_body)
                and error_body.get("message") == "Invalid limit"
                and "limit" in parameters
            ):
                raise SpotifyError(
                    f"Spotify returned HTTP 400 Invalid limit: {context}. "
                    f"Spotify rejected album page size {parameters['limit']}. "
                    "Try a smaller --album-limit "
                    "(for example --album-limit 1). "
                    "The maximum accepted page size is not known for this run. "
                    "No automatic retry or page-size change was made."
                )
            raise SpotifyError(
                f"Spotify returned HTTP {response.status_code}: {context}."
            )
        if not shapes.is_mapping(body):
            raise SpotifyError(
                f"Spotify returned an invalid response: {context}."
            )
        return body

    def _access_token(self, client_id: str, client_secret: str) -> str:
        body = self._request_json(
            "POST",
            "https://accounts.spotify.com/api/token",
            data={"grant_type": "client_credentials"},
            auth=(client_id, client_secret),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        token = body.get("access_token")
        if not isinstance(token, str) or not token:
            raise AuthenticationError("Spotify did not return an access token.")
        return token

    def _resolve_token(
        self,
        access_token: str | None,
        client_id: str | None,
        client_secret: str | None,
    ) -> str:
        self._secrets.update(
            value for value in (access_token, client_id, client_secret) if value
        )
        if access_token is not None:
            self._token = access_token
        elif self._token is None:
            if client_id is None or client_secret is None:
                raise AuthenticationError(
                    "Spotify authentication is incomplete."
                )
            self._token = self._access_token(client_id, client_secret)
        self._secrets.add(self._token)
        return self._token

    def artist_albums(
        self,
        artist_id: str,
        *,
        access_token: str | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        market: str | None = None,
        limit: int = 50,
    ) -> list[object]:
        """Read all album pages in the artist's Albums category.

        Args:
            artist_id: Spotify artist ID.
            access_token: App-only token, if supplied.
            client_id: Developer Client ID, if supplied.
            client_secret: Developer Client Secret, if supplied.
            market: Optional Spotify market.
            limit: Album items per request page.

        Returns:
            All album records in API order, including duplicate IDs.

        Raises:
            AuthenticationError: Authentication is incomplete or rejected.
            SpotifyError: A request fails or pagination is incomplete.
        """
        token = self._resolve_token(access_token, client_id, client_secret)
        headers = {"Authorization": f"Bearer {token}"}
        url = f"https://api.spotify.com/v1/artists/{artist_id}/albums"
        params: dict[str, str | int] = {
            "include_groups": "album",
            "limit": limit,
        }
        if market is not None:
            params["market"] = market
        seen_urls: set[str] = set()
        albums: list[object] = []
        expected_total: int | None = None

        while url:
            current = httpx.URL(url)
            if (
                current.host != "api.spotify.com"
                or current.scheme != "https"
                or current.port not in (None, 443)
                or current.userinfo
            ):
                raise SpotifyError("Spotify returned an unsafe pagination URL.")
            if current.path != f"/v1/artists/{artist_id}/albums":
                raise SpotifyError(
                    "Spotify returned an unexpected pagination URL."
                )
            if seen_urls:
                current = current.copy_merge_params({"limit": limit})
            if (
                len(seen_urls) > 0
                and market is not None
                and current.params.get("market") != market
            ):
                current = current.copy_merge_params({"market": market})
            canonical_url = str(current)
            if canonical_url in seen_urls:
                raise SpotifyError(
                    "Spotify returned a repeated pagination URL."
                )
            seen_urls.add(canonical_url)
            body = self._request_json(
                "GET",
                str(current),
                params=params if len(seen_urls) == 1 else None,
                headers=headers,
            )
            params = {}
            items = body.get("items")
            total = body.get("total")
            next_url = body.get("next")
            if (
                not shapes.is_list(items)
                or not isinstance(total, int)
                or isinstance(total, bool)
                or total < 0
                or ("next" not in body)
                or (next_url is not None and not isinstance(next_url, str))
            ):
                raise SpotifyError(
                    "Spotify returned an incomplete album listing."
                )
            if expected_total is None:
                expected_total = total
            elif total != expected_total:
                raise SpotifyError(
                    "Spotify album listing changed during pagination."
                )
            albums.extend(items)
            logger.debug(
                "Album catalogue page={} received={} "
                "accumulated={} expected={}",
                len(seen_urls),
                len(items),
                len(albums),
                expected_total,
            )
            if next_url is None:
                url = ""
            else:
                url = next_url

        if expected_total is None or len(albums) != expected_total:
            raise SpotifyError("Spotify returned an incomplete album listing.")
        return albums


def _redacted_json(body: object, known_secrets: set[str]) -> str:
    sensitive_keys = {
        "authorization",
        "clientid",
        "clientsecret",
        "accesstoken",
        "refreshtoken",
        "idtoken",
        "token",
        "secret",
        "password",
        "apikey",
        "cookie",
        "setcookie",
    }
    secrets = set(known_secrets)

    def sensitive(key: object) -> bool:
        return isinstance(key, str) and "".join(
            character for character in key.lower() if character.isalnum()
        ) in (sensitive_keys)

    def collect(value: object, private: bool = False) -> None:
        if shapes.is_mapping(value):
            for key, item in value.items():
                collect(item, private or sensitive(key))
        elif shapes.is_list(value):
            for item in value:
                collect(item, private)
        elif private and isinstance(value, str) and value:
            secrets.add(value)

    collect(body)
    ordered_secrets = sorted(secrets, key=len, reverse=True)

    def redact(value: object) -> object:
        if shapes.is_mapping(value):
            return {
                redact(key): "[REDACTED]" if sensitive(key) else redact(item)
                for key, item in value.items()
            }
        if shapes.is_list(value):
            return [redact(item) for item in value]
        if isinstance(value, str):
            for secret in ordered_secrets:
                value = value.replace(secret, "[REDACTED]")
        return value

    return json.dumps(redact(body), ensure_ascii=True)


def _safe_endpoint(url: str) -> str:
    parsed = httpx.URL(url)
    if parsed.host == "accounts.spotify.com" and parsed.path == "/api/token":
        return "accounts.spotify.com/api/token"
    if parsed.host == "api.spotify.com" and re.fullmatch(
        r"/v1/artists/[A-Za-z0-9]{22}/albums",
        parsed.path,
    ):
        return f"api.spotify.com{parsed.path}"
    return "unrecognized Spotify endpoint"


def _safe_parameter(key: str, value: str) -> bool:
    if key == "market":
        return len(value) == 2 and value.isascii() and value.isalpha()
    if key == "include_groups":
        return value == "album"
    return value.isascii() and value.isdecimal() and len(value) <= 10
