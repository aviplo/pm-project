"""Maps application errors to HTTP responses, in one place."""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.errors import TaskAlreadyEndedError, TaskNotFoundError

TASK_NOT_FOUND_MESSAGE = "Task not found"


def register_error_handlers(application: FastAPI) -> None:
    application.add_exception_handler(TaskNotFoundError, _task_not_found)
    application.add_exception_handler(TaskAlreadyEndedError, _task_already_ended)


async def _task_not_found(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": TASK_NOT_FOUND_MESSAGE},
    )


async def _task_already_ended(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(error)})
