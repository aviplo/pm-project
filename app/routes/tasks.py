"""Task endpoints: submit a task, read its status and read its result."""

from uuid import UUID

from fastapi import APIRouter, status

from app.dependencies import SessionDependency, WorkStarterDependency
from app.schemas.result import TaskResultDetails
from app.schemas.task import TaskAccepted, TaskDetails, TaskSubmission
from app.services import result_service, submission_service, task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def submit_task(
    submission: TaskSubmission,
    session: SessionDependency,
    start_work_after_commit: WorkStarterDependency,
) -> TaskAccepted:
    task = submission_service.accept_task(
        session,
        start_work_after_commit,
        goal=submission.goal,
        constraints=submission.constraints,
        output_format=submission.output_format,
    )
    return TaskAccepted.model_validate(task)


@router.get("/{task_id}")
async def read_task(task_id: UUID, session: SessionDependency) -> TaskDetails:
    task = await task_service.get_task(session, task_id)
    return TaskDetails.model_validate(task)


@router.get("/{task_id}/result")
async def read_task_result(task_id: UUID, session: SessionDependency) -> TaskResultDetails:
    report = await result_service.get_task_result(session, task_id)
    return TaskResultDetails.model_validate(report)
