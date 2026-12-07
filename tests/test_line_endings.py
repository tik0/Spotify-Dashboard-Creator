"""Test the LF command with real temporary Git repositories."""

import json
import pathlib
import subprocess
import sys

import pytest

_CHECK = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "check_lf.py"


def _git(repository: pathlib.Path, *arguments: str) -> bytes:
    return subprocess.run(
        ["git", "--no-pager", "-C", str(repository), *arguments],
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout


@pytest.fixture
def repository(tmp_path: pathlib.Path) -> pathlib.Path:
    _git(tmp_path, "init", "--quiet")
    _git(tmp_path, "config", "core.autocrlf", "false")
    (tmp_path / ".gitattributes").write_bytes(b"* text=auto eol=lf\n")
    return tmp_path


def _check(repository: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_CHECK)],
        cwd=repository,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("content", "exit_code"),
    [
        (b"first\nsecond\n", 0),
        (b"first\r\nsecond\r\n", 1),
        (b"first\rsecond\r", 1),
    ],
    ids=["LF", "CRLF", "lone-CR"],
)
def test_lf_command_checks_working_tree_without_rewriting(
    repository: pathlib.Path,
    content: bytes,
    exit_code: int,
) -> None:
    path = repository / "Album names \u00e4.txt"
    path.write_bytes(b"first\nsecond\n")
    _git(repository, "add", "--", ".")
    index = _git(repository, "ls-files", "--stage", "-z")
    path.write_bytes(content)
    result = _check(repository)
    assert result.returncode == exit_code, result.stdout + result.stderr
    if exit_code:
        assert json.dumps(path.name, ensure_ascii=True) in result.stdout
        assert "first" not in result.stdout + result.stderr
    assert path.read_bytes() == content
    assert _git(repository, "ls-files", "--stage", "-z") == index


@pytest.mark.parametrize("attribute", ["", "*.bin binary\n", "*.bin -text\n"])
def test_lf_command_preserves_git_binary_files(
    repository: pathlib.Path,
    attribute: str,
) -> None:
    attributes = repository / ".gitattributes"
    attributes.write_bytes(b"* text=auto eol=lf\n" + attribute.encode())
    path = repository / "Cover image \u00e4.bin"
    content = (
        b"\x00image\r\nbinary\rdata" if not attribute else b"image\r\nbinary\r"
    )
    path.write_bytes(content)
    _git(repository, "add", "--", ".")
    index = _git(repository, "ls-files", "--stage", "-z")
    result = _check(repository)
    assert result.returncode == 0, result.stdout + result.stderr
    assert path.read_bytes() == content
    assert _git(repository, "ls-files", "--stage", "-z") == index


@pytest.mark.parametrize("attribute", ["* text=auto eol=lf\n", "* text\n"])
def test_lf_command_rejects_lone_cr_already_in_index(
    repository: pathlib.Path,
    attribute: str,
) -> None:
    (repository / ".gitattributes").write_bytes(attribute.encode())
    path = repository / "new.txt"
    path.write_bytes(b"first\rsecond\r")
    _git(repository, "add", "--", ".")
    result = _check(repository)
    assert result.returncode == 1, result.stdout + result.stderr
    assert '"new.txt"' in result.stdout


def test_lf_command_excludes_private_and_generated_files(
    repository: pathlib.Path,
) -> None:
    paths = [
        ".venv/private.txt",
        "venv/private.txt",
        ".pytest_cache/private.txt",
        ".ruff_cache/private.txt",
        ".mypy_cache/private.txt",
        "__pycache__/private.txt",
        ".cache/private.txt",
        ".env",
        ".env.local",
    ]
    for name in paths:
        path = repository / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"private data\r\n")
    _git(repository, "add", "--", ".")
    (repository / "untracked-secret.txt").write_bytes(b"private data\r\n")
    (repository / ".git" / "private.txt").write_bytes(b"private data\r\n")
    result = _check(repository)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "private" not in result.stdout + result.stderr


def test_lf_command_reports_check_failure_outside_git(
    tmp_path: pathlib.Path,
) -> None:
    result = _check(tmp_path)
    assert result.returncode == 2
    assert "Could not read Git metadata" in result.stderr
    assert "LF check passed" not in result.stdout


def test_lf_command_skips_symlinks_without_reading_targets(
    repository: pathlib.Path,
    tmp_path: pathlib.Path,
) -> None:
    target = tmp_path.parent / f"{tmp_path.name}-private.txt"
    target.write_bytes(b"private data\r\n")
    link = repository / "link.txt"
    try:
        try:
            link.symlink_to(target)
        except OSError:
            pytest.skip("This OS does not permit test symlinks.")
        _git(repository, "add", "--", ".")
        result = _check(repository)
        assert result.returncode == 0, result.stdout + result.stderr
        assert target.read_bytes() == b"private data\r\n"
    finally:
        target.unlink()
