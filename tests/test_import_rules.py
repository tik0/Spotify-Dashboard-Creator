"""Test module-import rules through the check command."""

import pathlib
import subprocess
import sys

import pytest

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_CHECK = _ROOT / "scripts" / "check_imports.py"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import pathlib\n", 0),
        ("from pathlib import Path\n", 1),
        ("from pathlib import Path as FilePath\n", 1),
        ("from pathlib import *\n", 1),
        ("from loguru import logger\n", 0),
        ("from typing import TypeGuard\n", 0),
        ("from collections.abc import Callable\n", 0),
        ("from spotify_dashboards import main\n", 1),
        ("from spotify_dashboards import spotify\n", 0),
        ("from spotify_dashboards.domain import Album\n", 1),
        ("from urllib import parse\n", 0),
        ("from __future__ import annotations\n", 0),
        (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from loguru import Record\n",
            0,
        ),
        ("from loguru import Record\n", 1),
        ("from loguru import logger, Record\n", 1),
    ],
)
def test_import_check_accepts_modules_and_approved_exceptions(
    tmp_path: pathlib.Path,
    source: str,
    expected: int,
) -> None:
    path = tmp_path / "Import rules \u00e4.py"
    path.write_text(source, encoding="utf-8", newline="\n")
    result = subprocess.run(
        [sys.executable, str(_CHECK), str(path)],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == expected, result.stdout + result.stderr
    if expected:
        assert "Use a module import" in result.stdout
        assert ":1:" in result.stdout


def test_import_check_reports_syntax_errors(tmp_path: pathlib.Path) -> None:
    path = tmp_path / "invalid.py"
    path.write_text("from invalid import (\n", encoding="utf-8", newline="\n")
    result = subprocess.run(
        [sys.executable, str(_CHECK), str(path)],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 2
    assert "Could not parse Python file" in result.stderr


def test_import_check_resolves_modules_without_running_them(
    tmp_path: pathlib.Path,
) -> None:
    package = tmp_path / "package"
    package.mkdir()
    (package / "__init__.py").write_text(
        'raise RuntimeError("Do not import this package.")\n',
        encoding="utf-8",
        newline="\n",
    )
    (package / "child.py").write_text(
        'raise RuntimeError("Do not import this module.")\n',
        encoding="utf-8",
        newline="\n",
    )
    source = package / "consumer.py"
    source.write_text("from . import child\n", encoding="utf-8", newline="\n")
    result = subprocess.run(
        [sys.executable, str(_CHECK), str(source)],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
