"""ORM model: the final result of a completed task."""

from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class TaskResult(Base):
    """Its own table and not columns on the task: the task row is read on every status
    check, and the content can be long. The format is the task's `output_format`."""

    __tablename__ = "task_results"

    # A task has one result at most, so the task is the key.
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id"), primary_key=True)
    content: Mapped[str] = mapped_column(Text)
    # Which step contributed what, with the agent and the steps that step is built on.
    provenance: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Where outputs disagreed, and what the synthesizer chose.
    conflicts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    # Counted by the service, never the model's own claim.
    word_count: Mapped[int]
