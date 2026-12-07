"""Configure safe, per-tool diagnostic logs."""

from __future__ import annotations

import contextlib
import datetime
import pathlib
import sys
from collections.abc import Iterator
from typing import TYPE_CHECKING

from loguru import logger

from spotify_dashboards import domain

if TYPE_CHECKING:
    from loguru import Record

LOG_LEVELS = (
    "TRACE",
    "DEBUG",
    "INFO",
    "SUCCESS",
    "WARNING",
    "ERROR",
    "CRITICAL",
)
_FORMAT = "{time:YYYY-MM-DDTHH:mm:ss.SSS!UTC} | {level: <8} | {message}"


def _format_record(record: Record) -> str:
    if record["extra"].get("run_summary"):
        return "\n{message}\n"
    return _FORMAT + "\n"


def log_summary(content: str) -> None:
    """Write a formatted summary to all active log destinations."""
    logger.bind(run_summary=True).info("{}", content.rstrip())


@contextlib.contextmanager
def diagnostic_logging(
    *, verbose: bool, directory: str | None, level: str, tool_name: str
) -> Iterator[None]:
    """Open the selected log destinations and close them after the run.

    Args:
        verbose: Enable stdout logs.
        directory: Directory for a timestamped log file, or None.
        level: Minimum log level. Summaries always pass the filter.
        tool_name: Name used to distinguish this tool's log files.

    Yields:
        Control to the run while its log destinations are open.

    Raises:
        ApplicationError: The file destination cannot be opened.
        OSError: A destination cannot be written or closed.
    """
    logger.remove()

    def include_record(record: Record) -> bool:
        return (
            record["extra"].get("run_summary", False)
            or record["level"].no >= logger.level(level).no
        )

    try:
        if verbose:
            logger.add(
                sys.stdout,
                level="TRACE",
                filter=include_record,
                format=_format_record,
                colorize=False,
                backtrace=False,
                diagnose=False,
                catch=False,
            )
        if directory is not None:
            destination = pathlib.Path(directory).expanduser()
            try:
                destination.mkdir(parents=True, exist_ok=True)
                timestamp = datetime.datetime.now(datetime.UTC).strftime(
                    "%Y%m%dT%H%M%S.%fZ"
                )
                logger.add(
                    destination / f"{tool_name}-{timestamp}.log",
                    level="TRACE",
                    filter=include_record,
                    format=_format_record,
                    encoding="utf-8",
                    backtrace=False,
                    diagnose=False,
                    catch=False,
                )
            except OSError as error:
                raise domain.ApplicationError(
                    "Could not open the diagnostic log; "
                    "no output was published."
                ) from error
        yield
    finally:
        logger.remove()
