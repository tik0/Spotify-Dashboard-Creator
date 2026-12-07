"""Check tracked working-tree text without changing files or the Git index."""

import json
import os
import pathlib
import stat
import subprocess
import sys
import tempfile

_EXCLUDED_DIRECTORIES = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".cache",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
}


class CheckError(Exception):
    """Report a check failure without file contents or command output."""


def _git(
    root: pathlib.Path, *arguments: str, input_data: bytes | None = None
) -> bytes:
    result = subprocess.run(
        ["git", "--no-pager", "-C", str(root), *arguments],
        input=input_data,
        capture_output=True,
        check=False,
        timeout=60,
    )
    if result.returncode:
        raise CheckError("Could not read Git metadata.")
    return result.stdout


def _tracked_files(root: pathlib.Path) -> list[bytes]:
    paths: list[bytes] = []
    for entry in _git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, _, stage = metadata.split()
        path = pathlib.Path(os.fsdecode(name))
        if (
            any(part in _EXCLUDED_DIRECTORIES for part in path.parts)
            or path.name == ".env"
            or path.name.startswith(".env.")
            or mode in {b"120000", b"160000"}
        ):
            continue
        if stage != b"0":
            raise CheckError("Resolve Git conflicts before checking LF.")
        destination = root / path
        try:
            file_stat = destination.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(file_stat.st_mode):
            continue
        if not destination.resolve().is_relative_to(root):
            raise CheckError(
                f"Path is outside the repository: {ascii(str(path))}"
            )
        if not stat.S_ISREG(file_stat.st_mode):
            raise CheckError(f"Not a regular file: {ascii(str(path))}")
        paths.append(name)
    return paths


def _has_cr(path: pathlib.Path) -> bool:
    with path.open("rb") as stream:
        while block := stream.read(65536):
            if b"\r" in block:
                return True
    return False


def _is_binary(
    root: pathlib.Path, path: pathlib.Path, empty: pathlib.Path
) -> bool:
    # Git's diff classification keeps lone CR text distinct from NUL binaries.
    result = subprocess.run(
        [
            "git",
            "--no-pager",
            "-C",
            str(root),
            "diff",
            "--no-index",
            "--no-ext-diff",
            "--no-textconv",
            "--numstat",
            "-z",
            "--",
            str(empty),
            str(path),
        ],
        capture_output=True,
        check=False,
        timeout=60,
    )
    if result.returncode not in {0, 1}:
        raise CheckError(
            f"Could not classify file: {ascii(str(path.relative_to(root)))}"
        )
    return result.stdout.startswith(b"-\t-\t")


def main() -> int:
    """Return 1 for non-LF text, 2 for check errors, or 0 for success."""
    try:
        root = pathlib.Path(
            os.fsdecode(
                _git(pathlib.Path.cwd(), "rev-parse", "--show-toplevel").rstrip(
                    b"\n"
                )
            )
        ).resolve()
        names = _tracked_files(root)
        attributes = _git(
            root,
            "check-attr",
            "-z",
            "--stdin",
            "text",
            input_data=b"".join(name + b"\0" for name in names),
        ).split(b"\0")
        violations: list[str] = []
        with tempfile.TemporaryDirectory(prefix="check-lf-") as temporary:
            empty = pathlib.Path(temporary) / "empty"
            empty.write_bytes(b"")
            for index in range(0, len(attributes) - 1, 3):
                name, _, text = attributes[index : index + 3]
                path = root / os.fsdecode(name)
                if text == b"unset":
                    continue
                if text in {b"auto", b"unspecified"} and _is_binary(
                    root, path, empty
                ):
                    continue
                if _has_cr(path):
                    violations.append(os.fsdecode(name))
        for violation in violations:
            print(f"Non-LF text: {json.dumps(violation, ensure_ascii=True)}")
        if violations:
            return 1
        print("LF check passed.")
        return 0
    except (CheckError, OSError, subprocess.TimeoutExpired) as error:
        message = (
            str(error)
            if isinstance(error, CheckError)
            else "Could not complete the LF check."
        )
        print(message, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
