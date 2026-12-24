"""ORM model: one step of a plan, with its status and what it produced."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.step import StepStatus
from app.models.base import Base
from app.models.text_enum import TextEnum, sql_list_of_values

ALLOWED_STATUSES = sql_list_of_values(StepStatus)


class ExecutionStep(Base):
    __tablename__ = "execution_steps"
    __table_args__ = (
        CheckConstraint(f"status IN ({ALLOWED_STATUSES})", name="ck_execution_steps_status"),
    )

    plan_id: Mapped[UUID] = mapped_column(ForeignKey("execution_plans.id"), primary_key=True)
    # The id the planner gave the step, such as "step_1". Unique inside its plan only.
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    # Where the step stands in the plan, so the steps are read back in the planner's order.
    position: Mapped[int]
    agent: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    input: Mapped[str] = mapped_column(Text)
    dependencies: Mapped[list[str]] = mapped_column(JSONB)
    status: Mapped[StepStatus] = mapped_column(TextEnum(StepStatus))

    # How many LLM calls the step made: more than one when a failed call was sent again.
    # Stored after each call that failed and when the step ends, so a call that was cut
    # is not counted.
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))

    # Filled in as the step runs; all null for a step that has not started.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the step ended: it completed, failed, was cancelled, or was skipped without running.
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the model wrote: content, sources and confidence. Null unless the step completed.
    output: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # The sums over all attempts of the step. The tokens are kept apart because the two
    # are priced differently; tokens used is their sum.
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    # How long the LLM calls took, without the time the step waited for a free slot or
    # between two attempts.
    execution_time_ms: Mapped[int | None]
    # Why the step failed, was skipped or was cancelled, in words a client can read. Null
    # for any other status.
    error: Mapped[str | None] = mapped_column(Text)
