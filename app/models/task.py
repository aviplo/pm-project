"""ORM model: a submitted task and its status."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.task import OutputFormat, TaskStatus
from app.models.base import Base
from app.models.text_enum import TextEnum

ALLOWED_STATUSES = ", ".join(f"'{status.value}'" for status in TaskStatus)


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
