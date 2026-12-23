"""Typed application errors that services raise."""

from uuid import UUID


class ApplicationError(Exception):
    """Base of every error the application raises on purpose."""


class TaskNotFoundError(ApplicationError):
    def __init__(self, task_id: UUID) -> None:
        super().__init__(f"Task {task_id} does not exist")
        self.task_id = task_id
