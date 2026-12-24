"""The failure policy: after a failed LLM call, send it again after a wait, or give up."""

import pytest

from app.domain.failure_policy import (
    FailureKind,
    GiveUp,
    SendAgain,
    decide_after_a_failed_call,
)


def decisions_for_failures_in_a_row(kind: FailureKind, failures: int) -> list[SendAgain | GiveUp]:
    """What the policy decides after the first, the second ... failure of that one kind."""
    return [
        decide_after_a_failed_call(kind, failures_of_this_kind=failure, calls_made=failure)
        for failure in range(1, failures + 1)
    ]


@pytest.mark.parametrize(
    ("kind", "decisions"),
    [
        pytest.param(
            FailureKind.RATE_LIMITED_OR_UNAVAILABLE,
            [SendAgain(wait_seconds=5), SendAgain(wait_seconds=20), GiveUp()],
            id="a rate limit, a server error or a connection error gets 3 attempts, "
            "after 5 and 20 seconds",
        ),
        pytest.param(
            FailureKind.TIMED_OUT,
            [SendAgain(wait_seconds=0), GiveUp()],
            id="a timeout gets 2 attempts with no wait",
        ),
        pytest.param(
            FailureKind.OVERLOADED,
            [
                SendAgain(wait_seconds=15),
                SendAgain(wait_seconds=30),
                SendAgain(wait_seconds=60),
                GiveUp(),
            ],
            id="an overload gets 4 attempts, after 15, 30 and 60 seconds",
        ),
    ],
)
def test_an_error_that_can_pass_by_itself_is_sent_again_until_its_attempts_are_used(
    kind: FailureKind, decisions: list[SendAgain | GiveUp]
) -> None:
    assert decisions_for_failures_in_a_row(kind, failures=len(decisions)) == decisions


def test_an_error_that_cannot_pass_by_itself_is_not_sent_again() -> None:
    decision = decide_after_a_failed_call(
        FailureKind.NOT_RETRIED, failures_of_this_kind=1, calls_made=1
    )

    assert decision == GiveUp()


def test_no_request_is_sent_more_than_six_times_whatever_the_mix_of_errors() -> None:
    # Each of these failures is the first of its kind, so its own count would allow a retry.
    after_the_fifth_call = decide_after_a_failed_call(
        FailureKind.OVERLOADED, failures_of_this_kind=1, calls_made=5
    )
    after_the_sixth_call = decide_after_a_failed_call(
        FailureKind.OVERLOADED, failures_of_this_kind=1, calls_made=6
    )

    assert after_the_fifth_call == SendAgain(wait_seconds=15)
    assert after_the_sixth_call == GiveUp()
