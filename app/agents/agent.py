"""An agent: one role with a fixed system prompt and a fixed list of actions."""

import time
from dataclasses import dataclass

from app.adapters.llm.provider import LLMProvider
from app.domain.agent_output import AgentAnswer, AgentOutput
from app.domain.step import StepStatus
from app.domain.task import TaskConstraints
from app.errors import UnknownActionError
from app.prompts.step_request import build_step_request

MILLISECONDS_PER_SECOND = 1000


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    actions: tuple[str, ...]
    system_prompt: str


class Agent:
    def __init__(self, definition: AgentDefinition, provider: LLMProvider) -> None:
        self._definition = definition
        self._provider = provider

    @property
    def name(self) -> str:
        return self._definition.name

    @property
    def actions(self) -> tuple[str, ...]:
        return self._definition.actions

    async def run(
        self, step_id: str, action: str, instruction: str, constraints: TaskConstraints
    ) -> AgentOutput:
        """Makes one LLM call for one step and returns its checked output."""
        if action not in self.actions:
            raise UnknownActionError(self.name, action)

        started_at = time.perf_counter()
        llm_answer = await self._provider.generate_answer(
            system_prompt=self._definition.system_prompt,
            user_prompt=build_step_request(action, instruction, constraints),
            answer_type=AgentAnswer,
        )
        elapsed_seconds = time.perf_counter() - started_at
        return AgentOutput(
            step_id=step_id,
            agent=self.name,
            status=StepStatus.COMPLETED,
            output=llm_answer.answer,
            tokens_used=llm_answer.input_tokens + llm_answer.output_tokens,
            execution_time_ms=round(elapsed_seconds * MILLISECONDS_PER_SECOND),
            input_tokens=llm_answer.input_tokens,
            output_tokens=llm_answer.output_tokens,
        )
