"""Publish complete output files atomically."""

from __future__ import annotations

import os
import pathlib
import tempfile

from spotify_dashboards import domain


def check_output(value: str, *, force: bool) -> pathlib.Path:
    """Reject an existing output before any run side effects."""
    path = pathlib.Path(value).expanduser().absolute()
    if force:
        return path
    try:
        path.lstat()
    except FileNotFoundError:
        return path
    except OSError as error:
        raise domain.ApplicationError(
            "Could not check the output path."
        ) from error
    raise domain.ApplicationError(
        "Output file already exists. Use -f to overwrite it."
    )


def publish(
    path: pathlib.Path, content: str, *, replace_existing: bool
) -> None:
    """Write a complete file without exposing a partial result."""
    temporary_path: pathlib.Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = pathlib.Path(temporary.name)
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        if replace_existing:
            os.replace(temporary_path, path)
            temporary_path = None
        else:
            os.link(temporary_path, path)
    except FileExistsError as error:
        raise domain.ApplicationError(
            "Output file already exists. Use -f to overwrite it."
        ) from error
    except OSError as error:
        raise domain.ApplicationError(
            "Could not publish the output file."
        ) from error
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
