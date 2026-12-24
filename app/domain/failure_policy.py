"""The failure policy: what to do after an LLM call has failed, and after a step has.

The whole policy is in this file: which kinds of failure are sent again, how many times,
and how long to wait first; which steps are skipped once a step has failed for good; and
whether a plan with a failed step still gives a result.
The numbers are constants and not settings, because nobody tunes them per deployment.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.domain.plan import PlanStep
from app.domain.synthesis import final_steps, steps_a_step_is_built_on


class FailureKind(StrEnum):
    """Why an LLM call failed, as far as the policy needs to tell failures apart."""

    # A rate limit, a server error and a connection error are one kind: they get the same
    # attempts and share one count of them.
    RATE_LIMITED_OR_UNAVAILABLE = "rate_limited_or_unavailable"
    TIMED_OUT = "timed_out"
    OVERLOADED = "overloaded"
    # Sending the same request again would fail the same way: a refusal, a rejected request,
    # or an answer that is invalid or cut off.
    NOT_RETRIED = "not_retried"


@dataclass(frozen=True)
class SendAgain:
    wait_seconds: float


@dataclass(frozen=True)
class GiveUp:
    pass


# Rate limits are counted per minute, so a wait of a second or two would mostly fail again.
WAITS_AFTER_A_RATE_LIMIT_OR_AN_UNAVAILABLE_PROVIDER = (5.0, 20.0)
# One more attempt and no wait: a call may take minutes, and the time has already passed.
WAITS_AFTER_A_TIMEOUT = (0.0,)
# An outage needs time to pass, so these are the longest waits.
WAITS_AFTER_AN_OVERLOAD = (15.0, 30.0, 60.0)
NO_FURTHER_ATTEMPT: tuple[float, ...] = ()
# Each kind counts its own failures, so an unlucky mix could go on for long without this.
MOST_CALLS_FOR_ONE_REQUEST = 6

# The wait before each further attempt. A kind gets one attempt more than it has waits.
WAITS_BY_FAILURE_KIND: dict[FailureKind, tuple[float, ...]] = {
    FailureKind.RATE_LIMITED_OR_UNAVAILABLE: WAITS_AFTER_A_RATE_LIMIT_OR_AN_UNAVAILABLE_PROVIDER,
    FailureKind.TIMED_OUT: WAITS_AFTER_A_TIMEOUT,
    FailureKind.OVERLOADED: WAITS_AFTER_AN_OVERLOAD,
    FailureKind.NOT_RETRIED: NO_FURTHER_ATTEMPT,
}


def decide_after_a_failed_call(
    kind: FailureKind, failures_of_this_kind: int, calls_made: int
) -> SendAgain | GiveUp:
    """Decides what follows a failed call.

    `failures_of_this_kind` counts the failure that just happened. Each kind counts its
    own failures, so a timeout after two rate limits still gets its second attempt.
    """
    if calls_made >= MOST_CALLS_FOR_ONE_REQUEST:
        return GiveUp()
    waits = WAITS_BY_FAILURE_KIND[kind]
    if failures_of_this_kind > len(waits):
        return GiveUp()
    return SendAgain(wait_seconds=waits[failures_of_this_kind - 1])


def steps_to_skip_after_the_failure_of(
    failed_step_id: str, steps: Sequence[PlanStep]
) -> list[PlanStep]:
    """The steps that depend on the failed step, directly or through other steps, in the
    plan's order. None of them can ever get the input it needs; every other step can."""
    return [step for step in steps if _is_built_on(step, failed_step_id, steps)]


def a_result_can_be_written(steps: Sequence[PlanStep], completed_step_ids: Collection[str]) -> bool:
    """Whether at least one final step completed.

    The result is written from the outputs of the final steps, so one of them is enough for
    a result, a partial one, and none of them leaves nothing to write it from.
    """
    return any(step.id in completed_step_ids for step in final_steps(steps))


def _is_built_on(step: PlanStep, other_step_id: str, steps: Sequence[PlanStep]) -> bool:
    ids_built_on = {built_on.id for built_on in steps_a_step_is_built_on(step.id, steps)}
    return other_step_id in ids_built_on
