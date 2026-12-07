"""Control HTTP at the installed CLI boundary and block real connections."""

import json
import os
import pathlib
import socket
import unittest.mock
from typing import NoReturn

import httpx


def _block_connection(*args: object, **kwargs: object) -> NoReturn:
    raise AssertionError("The installed CLI test must not open a connection.")


unittest.mock.patch.object(socket.socket, "connect", _block_connection).start()
unittest.mock.patch.object(
    socket.socket, "connect_ex", _block_connection
).start()

_fixtures = pathlib.Path(os.environ["HA_TEST_FIXTURES"])
_requests = pathlib.Path(os.environ["HA_TEST_REQUESTS"])
_responses = json.loads((_fixtures / "responses.json").read_text("utf-8"))


def _respond(request: httpx.Request) -> httpx.Response:
    with _requests.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(f"{request.method} {request.url}\n")
    key = f"{request.method} {request.url}"
    if key not in _responses:
        raise AssertionError(f"Unexpected external request: {key}")
    response = _responses[key]
    return httpx.Response(200, json=response)


def _handle(
    self: httpx.HTTPTransport, request: httpx.Request
) -> httpx.Response:
    return _respond(request)


unittest.mock.patch.object(
    httpx.HTTPTransport, "handle_request", _handle
).start()
