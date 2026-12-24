"""ORM model: the plan generated for a task."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.execution_step import ExecutionStep


class ExecutionPlan(Base):
    __tablename__ = "execution_plans"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    # Unique: a task has one plan, the final valid one.
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id"), unique=True)
    # Computed once, when the plan was validated, and never taken from the planner.
    parallel_groups: Mapped[list[list[str]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # Loaded together with the plan: steps are always read through their plan.
    steps: Mapped[list[ExecutionStep]] = relationship(
        order_by=ExecutionStep.position, lazy="selectin"
    )
