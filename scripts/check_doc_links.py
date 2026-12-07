"""Check local Markdown destinations without making network requests."""

import os
import pathlib
import subprocess
import sys
import unicodedata
import urllib.parse

import markdown_it
import markdown_it.token


def _headings(tokens: list[markdown_it.token.Token]) -> set[str]:
    anchors: set[str] = set()
    for index, block in enumerate(tokens):
        if block.type != "heading_open":
            continue
        text = "".join(
            child.content
            for child in tokens[index + 1].children or []
            if child.type in {"text", "code_inline", "image"}
        ).lower()
        base = "".join(
            character
            for character in text
            if character in " -_" or unicodedata.category(character)[0] in "LNM"
        ).replace(" ", "-")
        anchor = base
        suffix = 0
        while anchor in anchors:
            suffix += 1
            anchor = f"{base}-{suffix}"
        anchors.add(anchor)
    return anchors


def main() -> int:
    """Return 1 for broken links, 2 for check errors, or 0 for success."""
    try:
        location = subprocess.run(
            ["git", "--no-pager", "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=True,
            timeout=60,
        )
        root = pathlib.Path(
            os.fsdecode(location.stdout.rstrip(b"\n"))
        ).resolve()
        result = subprocess.run(
            ["git", "--no-pager", "-C", str(root), "ls-files", "--stage", "-z"],
            capture_output=True,
            check=True,
            timeout=60,
        )
        parser = markdown_it.MarkdownIt("commonmark")
        documents: dict[pathlib.Path, list[markdown_it.token.Token]] = {}

        def document(path: pathlib.Path) -> list[markdown_it.token.Token]:
            if path not in documents:
                documents[path] = parser.parse(path.read_text(encoding="utf-8"))
            return documents[path]

        broken = False
        for entry in result.stdout.split(b"\0"):
            if not entry:
                continue
            metadata, name = entry.split(b"\t", 1)
            mode, _, stage = metadata.split()
            path = root / os.fsdecode(name)
            if path.suffix.lower() != ".md" or mode in {b"120000", b"160000"}:
                continue
            if stage != b"0":
                raise ValueError("Resolve Git conflicts before checking links.")
            if path.is_symlink() or not path.exists():
                continue
            if not path.resolve().is_relative_to(root):
                raise ValueError("Markdown source is outside the repository.")
            source = path.relative_to(root).as_posix()
            for block in document(path):
                for token in block.children or []:
                    if token.type not in {"link_open", "image"}:
                        continue
                    attribute = "src" if token.type == "image" else "href"
                    href = token.attrGet(attribute) or ""
                    if not isinstance(href, str):
                        raise ValueError("Invalid Markdown destination.")
                    url = urllib.parse.urlsplit(href)
                    if url.scheme or url.netloc:
                        continue
                    decoded = urllib.parse.unquote(url.path)
                    if decoded.startswith("/"):
                        target = root / decoded.lstrip("/")
                    elif decoded:
                        target = path.parent / decoded
                    else:
                        target = path
                    target = target.resolve()
                    line = block.map[0] + 1 if block.map else 1
                    problem = ""
                    if not target.is_relative_to(root):
                        problem = "Target is outside the repository."
                    elif not target.exists():
                        problem = "Missing local target."
                    elif url.fragment and target.suffix.lower() == ".md":
                        fragment = urllib.parse.unquote(url.fragment)
                        if fragment not in _headings(document(target)):
                            problem = "Missing Markdown heading."
                    if problem:
                        print(f"{source}:{line}: {problem}")
                        broken = True
        if broken:
            return 1
        print("Documentation-link check passed.")
        return 0
    except (
        OSError,
        UnicodeError,
        ValueError,
        subprocess.SubprocessError,
    ):
        print(
            "Could not complete the documentation-link check.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
