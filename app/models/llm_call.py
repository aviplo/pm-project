"""ORM model: one LLM call of a task that is not a step of its plan."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.llm_call import LLMCallRole
from app.models.base import Base
from app.models.text_enum import TextEnum, sql_list_of_values

ALLOWED_ROLES = sql_list_of_values(LLMCallRole)


class LLMCall(Base):
    """A row per call and not a counter on the task: the number of these calls is not fixed,
    and a counter would lose which call cost what. A step keeps its numbers on its own row."""

    __tablename__ = "llm_calls"
    __table_args__ = (CheckConstraint(f"role IN ({ALLOWED_ROLES})", name="ck_llm_calls_role"),)

    id: Mapped[UUID] = mapped_column(primary_key=True)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("tasks.id"), index=True)
    role: Mapped[LLMCallRole] = mapped_column(TextEnum(LLMCallRole))
    # Kept apart because the two are priced differently.
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    duration_ms: Mapped[int]
    called_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
