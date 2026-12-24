"""ORM model: a submitted task and its status."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.progress import Progress, progress_of
from app.domain.task import OutputFormat, TaskStatus
from app.domain.trace import TraceEntry, execution_trace_of
from app.models.base import Base
from app.models.execution_plan import ExecutionPlan
from app.models.text_enum import TextEnum, sql_list_of_values

ALLOWED_STATUSES = sql_list_of_values(TaskStatus)


class Task(Base):
    __tablename__ = "tasks"
    # A text column with a check constraint, not a native enum: a new status is then an
    # ordinary migration.
    __table_args__ = (CheckConstraint(f"status IN ({ALLOWED_STATUSES})", name="ck_tasks_status"),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    goal: Mapped[str] = mapped_column(Text)
    constraints: Mapped[dict[str, Any]] = mapped_column(JSONB)
    output_format: Mapped[OutputFormat] = mapped_column(TextEnum(OutputFormat))
    status: Mapped[TaskStatus] = mapped_column(TextEnum(TaskStatus))
    # Why the task failed, in words a client can read. Null unless the status is failed.
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When the task reached a final status. Not `updated_at`, which any later change moves.
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the task runs out of time, computed once at submission so that it never moves.
    # Null for a task that was sent without a deadline.
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Loaded together with the task, because reading a task always shows its plan.
    plan: Mapped[ExecutionPlan | None] = relationship(lazy="selectin")

    @property
    def progress(self) -> Progress | None:
        """Derived from the steps each time it is read. None until the task has a plan."""
        return progress_of(self.plan.steps) if self.plan is not None else None

    @property
    def execution_trace(self) -> list[TraceEntry]:
        """Derived from the steps each time it is read, so it is never stored twice."""
        return execution_trace_of(self.plan.steps) if self.plan is not None else []
