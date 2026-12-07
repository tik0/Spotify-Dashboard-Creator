"""Test offline Markdown checks through the command in temporary Git repos."""

import pathlib
import subprocess
import sys

import pytest

_CHECK = (
    pathlib.Path(__file__).resolve().parents[1]
    / "scripts"
    / "check_doc_links.py"
)


def _git(root: pathlib.Path, *arguments: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        check=True,
        timeout=30,
    )


@pytest.fixture
def repository(tmp_path: pathlib.Path) -> pathlib.Path:
    _git(tmp_path, "init", "-q")
    return tmp_path


def _write(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    _git(root, "add", "--", name)
    return path


def _run(root: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "import runpy, socket, sys\n"
            "def blocked(*args, **kwargs):\n"
            "    raise AssertionError('Network access is forbidden')\n"
            "socket.socket.connect = blocked\n"
            "socket.socket.connect_ex = blocked\n"
            "socket.create_connection = blocked\n"
            "runpy.run_path(sys.argv[1], run_name='__main__')\n",
            str(_CHECK),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_missing_local_link_fails_with_source_line(
    repository: pathlib.Path,
) -> None:
    _write(
        repository,
        "README.md",
        "# Guide\n\n[Missing](missing.md?token=SECRET_SENTINEL)\n",
    )
    result = _run(repository)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "README.md:3:" in result.stdout
    assert "Missing local target" in result.stdout
    assert "SECRET_SENTINEL" not in result.stdout + result.stderr


@pytest.mark.parametrize(
    ("fragment", "expected"),
    [
        ("quick-start", 0),
        ("quick-start-1", 0),
        ("quick-start-2", 0),
        ("quick-start-1-1", 0),
        ("café-你好", 0),
        ("setext-heading", 0),
        ("missing-heading", 1),
        ("Quick-Start", 1),
    ],
)
def test_heading_anchors(
    repository: pathlib.Path, fragment: str, expected: int
) -> None:
    _write(
        repository,
        "README.md",
        f"[Heading](#{fragment})\n\n"
        "# Quick *start*\n# Quick start\n# Quick start-1\n# Quick start\n"
        "## Café 你好!\n\nSetext heading\n---\n",
    )
    result = _run(repository)
    assert result.returncode == expected, result.stdout + result.stderr
    if expected:
        assert "Missing Markdown heading" in result.stdout


@pytest.mark.parametrize(
    "source",
    [
        "![Missing](missing.png)\n",
        "[![Missing](missing.png)](README.md)\n",
        "[Missing][target]\n\n[target]: missing.md\n",
        "[target][]\n\n[target]: missing.md\n",
        "[target]\n\n[target]: missing.md\n",
        "| One | Two |\n| --- | --- |\n| Fine | [Missing](missing.md) |\n",
    ],
)
def test_images_and_reference_links_are_checked(
    repository: pathlib.Path, source: str
) -> None:
    _write(repository, "README.md", source)
    result = _run(repository)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Missing local target" in result.stdout


def test_links_resolve_from_source_and_subdirectory_invocation(
    repository: pathlib.Path,
) -> None:
    _write(
        repository,
        "docs/Guide.md",
        "[Local](<../Other guide.md#café>)\n"
        "[Encoded](../Other%20guide.md#caf%C3%A9)\n"
        "[Directory](../docs/)\n"
        "[Root](/Other%20guide.md#café)\n"
        "[Query](../Other%20guide.md?view=1#café)\n",
    )
    _write(repository, "Other guide.md", "# Café\n")
    result = _run(repository / "docs")
    assert result.returncode == 0, result.stdout + result.stderr


def test_subdirectory_invocation_checks_the_whole_repository(
    repository: pathlib.Path,
) -> None:
    _write(repository, "README.md", "[Missing](missing.md)\n")
    (repository / "docs").mkdir()
    result = _run(repository / "docs")
    assert result.returncode == 1, result.stdout + result.stderr


def test_links_outside_repository_fail_without_reading_targets(
    repository: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.md"
    outside.write_bytes(b"\xff")
    try:
        _write(
            repository,
            "README.md",
            f"[Outside](../{outside.name}#secret)\n",
        )
        result = _run(repository)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "Target is outside the repository" in result.stdout
    finally:
        outside.unlink()


def test_examples_html_and_external_urls_are_not_checked(
    repository: pathlib.Path,
) -> None:
    _write(
        repository,
        "README.md",
        "```md\n[Example](missing.md)\n# Not a heading\n```\n\n"
        "    [Indented example](missing.md)\n\n"
        "`[Inline example](missing.md)`\n\n"
        "<!-- [Comment](missing.md) -->\n"
        '<a href="missing.md">HTML</a>\n\n'
        "[Web](https://unreachable.invalid/missing.md#absent)\n"
        "[Mail](mailto:somebody@example.invalid)\n"
        "[Network](//unreachable.invalid/missing.md)\n",
    )
    (repository / "untracked.md").write_text(
        "[Untracked](missing.md)\n", encoding="utf-8"
    )
    result = _run(repository)
    assert result.returncode == 0, result.stdout + result.stderr


def test_code_examples_do_not_create_heading_targets(
    repository: pathlib.Path,
) -> None:
    _write(repository, "README.md", "[Link](#example)\n\n```\n# Example\n```\n")
    result = _run(repository)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Missing Markdown heading" in result.stdout


def test_formatted_heading_text_and_no_file_changes(
    repository: pathlib.Path,
) -> None:
    path = _write(
        repository,
        "README.md",
        "[Code](#use-field_name--links)\n"
        "[Image](#a-small-cover)\n\n"
        "# Use `field_name` & [links](README.md)\n"
        "# ![A *small* cover](cover.png)\n",
    )
    (repository / "cover.png").write_bytes(b"image")
    before = path.read_bytes()
    index = subprocess.run(
        ["git", "-C", str(repository), "ls-files", "--stage"],
        capture_output=True,
        check=True,
    ).stdout
    result = _run(repository)
    assert result.returncode == 0, result.stdout + result.stderr
    assert path.read_bytes() == before
    assert (
        subprocess.run(
            ["git", "-C", str(repository), "ls-files", "--stage"],
            capture_output=True,
            check=True,
        ).stdout
        == index
    )


def test_working_tree_targets_and_non_markdown_fragments(
    repository: pathlib.Path,
) -> None:
    _write(
        repository,
        "README.md",
        "[Doc](docs/Target.MD#current)\n![Image](cover.png)\n"
        "[Code](example.py#L5)\n",
    )
    target = _write(repository, "docs/Target.MD", "# Previous\n")
    target.write_text("# Current\n", encoding="utf-8")
    (repository / "cover.png").write_bytes(b"\xff")
    (repository / "example.py").write_text("pass\n", encoding="utf-8")
    _write(repository, "deleted.md", "[Missing](missing.md)\n").unlink()
    result = _run(repository)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("kind", ["invalid-utf8", "not-a-repository"])
def test_check_errors_are_explicit(repository: pathlib.Path, kind: str) -> None:
    if kind == "invalid-utf8":
        _write(repository, "README.md", "# Valid\n").write_bytes(b"\xff")
        root = repository
    else:
        root = repository.parent
    result = _run(root)
    assert result.returncode == 2, result.stdout + result.stderr
    assert "Could not complete the documentation-link check" in result.stderr


def test_symlinks_outside_repository_are_not_read(
    repository: pathlib.Path,
) -> None:
    outside = repository.parent / f"{repository.name}-outside.md"
    outside.write_bytes(b"\xff")
    try:
        link = repository / "linked.md"
        try:
            link.symlink_to(outside)
        except OSError:
            pytest.skip("This platform does not permit test symlinks.")
        _git(repository, "add", "--", "linked.md")
        assert _run(repository).returncode == 0
        _write(repository, "README.md", "[Outside](linked.md#secret)\n")
        result = _run(repository)
        assert result.returncode == 1, result.stdout + result.stderr
        assert "Target is outside the repository" in result.stdout
    finally:
        outside.unlink()
