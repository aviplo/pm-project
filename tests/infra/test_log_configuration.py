"""The logging setup: which lines the service prints, and how a line names its task."""

import logging
from collections.abc import Iterator
from uuid import UUID

import pytest

from app.infra.logging import APP_LOGGER_NAME, configure_logging, task_in_the_log

TASK_ID = UUID("019b4c2e-7b1a-7c3d-9e4f-0a1b2c3d4e5f")
logger = logging.getLogger("app.services.some_service")


@pytest.fixture(autouse=True)
def logging_as_it_was_before_the_test() -> Iterator[None]:
    app_logger = logging.getLogger(APP_LOGGER_NAME)
    level_before = app_logger.level
    yield
    app_logger.handlers.clear()
    app_logger.setLevel(level_before)


def test_the_log_level_decides_which_lines_are_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("info")

    logger.debug("A detail")
    logger.info("A normal event")

    printed = capsys.readouterr().err
    assert "A normal event" in printed
    assert "A detail" not in printed


def test_the_debug_level_prints_the_details_too(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("DEBUG")

    logger.debug("A detail")

    assert "DEBUG [task=-] app.services.some_service: A detail" in capsys.readouterr().err


def test_a_line_names_the_task_it_was_written_for(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO")

    with task_in_the_log(TASK_ID):
        logger.info("Written during the work on a task")
    logger.info("Written outside any task")

    printed = capsys.readouterr().err
    assert f"[task={TASK_ID}] app.services.some_service: Written during the work" in printed
    assert "[task=-] app.services.some_service: Written outside any task" in printed


def test_configuring_twice_does_not_print_a_line_twice(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO")
    configure_logging("INFO")

    logger.info("Written once")

    assert capsys.readouterr().err.count("Written once") == 1
