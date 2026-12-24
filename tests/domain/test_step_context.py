"""Context passing: which outputs a step receives."""

from app.domain.step_context import StepOutput, outputs_a_step_receives

RESEARCH_ON_PYTHON = StepOutput(
    step_id="step_1", agent="research", content="Python reads like English.", sources=["python.org"]
)
RESEARCH_ON_JAVASCRIPT = StepOutput(
    step_id="step_2", agent="research", content="JavaScript runs in every browser.", sources=[]
)
CODE_EXAMPLES = StepOutput(step_id="step_4", agent="code", content="print('hello')", sources=[])
COMPLETED_OUTPUTS = {
    "step_1": RESEARCH_ON_PYTHON,
    "step_2": RESEARCH_ON_JAVASCRIPT,
    "step_4": CODE_EXAMPLES,
}


def test_a_step_receives_the_outputs_of_the_steps_it_depends_on_in_the_order_it_lists_them() -> (
    None
):
    received_outputs = outputs_a_step_receives(["step_2", "step_1"], COMPLETED_OUTPUTS)

    assert received_outputs == [RESEARCH_ON_JAVASCRIPT, RESEARCH_ON_PYTHON]


def test_a_step_does_not_receive_the_output_of_a_step_it_does_not_depend_on() -> None:
    received_outputs = outputs_a_step_receives(["step_1"], COMPLETED_OUTPUTS)

    assert received_outputs == [RESEARCH_ON_PYTHON]


def test_a_step_with_no_dependencies_receives_no_outputs() -> None:
    assert outputs_a_step_receives([], COMPLETED_OUTPUTS) == []
