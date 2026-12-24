"""Task endpoints: submit a task, read its status, read its result and cancel it."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, status

from app.dependencies import SessionDependency, TaskRunnerDependency, WorkStarterDependency
from app.schemas.error import ErrorMessage
from app.schemas.result import TaskResultDetails
from app.schemas.task import TaskAccepted, TaskCancelled, TaskDetails, TaskSubmission
from app.services import cancel_service, result_service, submission_service, task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])

# Only for the generated API docs. The answers themselves are made in `app/error_handlers.py`.
TASK_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"model": ErrorMessage, "description": "No task has this id."}
}
TASK_ALREADY_ENDED: dict[int | str, dict[str, Any]] = {
    status.HTTP_409_CONFLICT: {
        "model": ErrorMessage,
        "description": "The task is completed or failed, so it cannot be cancelled.",
    }
}


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def submit_task(
    submission: TaskSubmission,
    session: SessionDependency,
    start_work_after_commit: WorkStarterDependency,
) -> TaskAccepted:
    """Accepts a task and starts the work on it in the background.

    `deadline` is optional and is in seconds, counted from the submission:
    `{"goal": "Explain what a DAG is", "deadline": 600}` gives the task ten minutes. A task
    that has not finished by then ends as failed. Leaving it out, or sending null, means
    no limit. Any other form, such as a date, is rejected with 422.
    """
    task = submission_service.accept_task(
        session,
        start_work_after_commit,
        goal=submission.goal,
        constraints=submission.constraints,
        output_format=submission.output_format,
        deadline_seconds=submission.deadline,
    )
    return TaskAccepted.model_validate(task)


@router.get("/{task_id}", responses=TASK_NOT_FOUND)
async def read_task(task_id: UUID, session: SessionDependency) -> TaskDetails:
    task = await task_service.get_task(session, task_id)
    return TaskDetails.model_validate(task)


@router.get("/{task_id}/result", responses=TASK_NOT_FOUND)
async def read_task_result(task_id: UUID, session: SessionDependency) -> TaskResultDetails:
    report = await result_service.get_task_result(session, task_id)
    return TaskResultDetails.model_validate(report)


@router.post("/{task_id}/cancel", responses=TASK_NOT_FOUND | TASK_ALREADY_ENDED)
async def cancel_task(
    task_id: UUID, session: SessionDependency, task_runner: TaskRunnerDependency
) -> TaskCancelled:
    cancelled_task = await cancel_service.cancel_task(session, task_runner, task_id)
    return TaskCancelled.model_validate(cancelled_task)
