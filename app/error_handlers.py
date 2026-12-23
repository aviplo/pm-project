"""Maps application errors to HTTP responses, in one place."""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.errors import TaskNotFoundError

TASK_NOT_FOUND_MESSAGE = "Task not found"


def register_error_handlers(application: FastAPI) -> None:
    application.add_exception_handler(TaskNotFoundError, _task_not_found)


async def _task_not_found(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": TASK_NOT_FOUND_MESSAGE},
    )
