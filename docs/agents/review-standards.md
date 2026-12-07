# Review standards

Implementers apply these standards to edits. Reviewers check every applicable
rule below. Automated checks cover only the mechanical parts.
Use the [current requirements](../requirements.md) for behavior and evidence
limits.

## Python and portability

- Follow the
  [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html).
  Review the parts that Ruff cannot check, such as clear interfaces and useful
  docstrings. The active checks own layout, imports and type enforcement.
- Use module imports with the
  [approved exceptions](../../README.md#module-imports-and-timing-tests).
  Keep Loguru for application logs and the public CLI entry point stable.
- Choose standard-library APIs and dependencies that support Linux, macOS and
  Windows. Review new dependencies and changed file, process and path handling;
  Ruff's banned-API list is only a partial portability check.
  Keep OS-specific shell commands out of Python.
- Keep the three-OS [CI workflow](../../.github/workflows/checks.yml) active.
  Report the platforms actually tested. A WSL run is not native Windows or
  macOS evidence.

## Maintained text

- Write documentation, comments, docstrings, CLI help and messages in STE-style
  English: short sentences, active voice and consistent terms. Give one action
  per instruction. Explain unfamiliar technical terms.
- Treat the user's 80% ASD-STE100 target as a writing goal, not a measured or
  certified compliance score. No edition or controlled dictionary is supplied.
- Retain technical vocabulary when simpler words change the meaning.
  Protocol fields, CLI flags and code identifiers are exact technical forms,
  not text to simplify. State other necessary technical exceptions in the
  review. Preserve Spotify names and quoted external data unchanged.
- Preserve templates and generated reports unless the user requests changes
  to them.

## Cross-file consistency and safety

- Trace approved behavior changes through the implementation, tests,
  [requirements](../requirements.md) and [user guide](../../README.md).
  Check errors and output preservation as well as successful runs.
- Keep the README quickstart first. With CLI changes, update its full argument
  table: every argument, accepted values, defaults and behavior. The existing
  README/CLI test checks argument presence; reviewers check the descriptions.
- Keep credentials out of saved files, diagnostics and generated output.
  Check redaction and fixture provenance when changing capture or logging.
  Separate controlled-response tests from live acceptance evidence.

## Validation ownership

Run the [development commands](../../README.md#development-and-edit-rules)
for code edits. Use a focused test while iterating and the full suite at
completion. For documentation-only edits, check affected links and rule
coverage; run documentation tests where they exist.

| Area | Mechanical owner | Reviewer responsibility |
| --- | --- | --- |
| Lint and Google-style docstrings | Ruff lint in [pyproject.toml](../../pyproject.toml) | Remaining Google Python rules and clarity |
| Layout | Ruff format in [pyproject.toml](../../pyproject.toml) | Readability |
| Module imports | [Import check](../../scripts/check_imports.py) and [exceptions](../../README.md#module-imports-and-timing-tests) | Continued need for approved exceptions |
| Types | Strict mypy in [pyproject.toml](../../pyproject.toml) | Sound boundary validation |
| Text line endings | [LF check and repair procedure](../../README.md#lf-line-endings) | Keep repository text LF and binary files unchanged; track new files before checking |
| Local Markdown links | [Offline link check](../../README.md#local-documentation-links) | Link meaning, external URLs and HTML links or custom anchors outside the check's scope |
| Behavior | Offline tests and [three-OS CI](../../.github/workflows/checks.yml) | Cross-file contract, portability and accurate evidence claims |
| Text and safety | Selected regression tests | STE-style wording, complete CLI descriptions, original names and credential safety |
