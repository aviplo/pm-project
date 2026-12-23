"""Typed application errors that services raise."""


class TaskNotFoundError(Exception):
    """The requested task does not exist."""
