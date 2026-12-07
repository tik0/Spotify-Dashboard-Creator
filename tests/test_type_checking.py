"""Check that the configured type command rejects an invalid program."""

import pathlib
import shutil
import subprocess


def test_configured_type_checker_rejects_assignment(
    tmp_path: pathlib.Path,
) -> None:
    repository = pathlib.Path(__file__).resolve().parents[1]
    shutil.copyfile(repository / "pyproject.toml", tmp_path / "pyproject.toml")
    source = tmp_path / "src"
    source.mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "valid.py").write_text(
        "album_count: int = 1\n", encoding="utf-8", newline="\n"
    )
    (source / "invalid.py").write_text(
        'album_count: int = "not a number"\n',
        encoding="utf-8",
        newline="\n",
    )
    result = subprocess.run(
        ["uv", "run", "--project", str(repository), "--no-sync", "mypy"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "invalid.py:1: error:" in result.stdout
    assert "[assignment]" in result.stdout
