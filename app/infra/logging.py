"""The logging setup of the service: where its lines go, and how a line names its task."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

APP_LOGGER_NAME = "app"
# What a line shows in place of a task id when it was not written for a task.
NO_TASK = "-"
LINE_FORMAT = "%(asctime)s %(levelname)s [task=%(task_id)s] %(name)s: %(message)s"

# asyncio copies this into every asyncio task that is created, so the steps that the work
# on a task starts name the same task without being told its id.
_task_in_the_log: ContextVar[str] = ContextVar("task_in_the_log", default=NO_TASK)


def configure_logging(log_level: str) -> None:
    """Prints the lines of the service at this level and above. Call it once, at the start.

    Only the loggers of `app` are set up: the web server keeps its own lines and format.
    """
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(LINE_FORMAT))
    handler.addFilter(TaskOfTheLine())
    app_logger = logging.getLogger(APP_LOGGER_NAME)
    # Replaced and not added, so calling this a second time prints no line twice.
    app_logger.handlers = [handler]
    app_logger.setLevel(log_level.upper())


@contextmanager
def task_in_the_log(task_id: UUID) -> Generator[None]:
    """Every line written inside names this task, whichever module writes it."""
    task_before = _task_in_the_log.set(str(task_id))
    try:
        yield
    finally:
        _task_in_the_log.reset(task_before)


class TaskOfTheLine(logging.Filter):
    """Puts the task a line was written for on the line. It lets every line through."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.task_id = _task_in_the_log.get()
        return True
