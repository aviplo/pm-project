"""Makes an LLM call under the failure policy: a failed call is sent again when the policy
says so, after the wait the policy names."""

import logging
import random
from collections import Counter
from collections.abc import Awaitable, Callable

from app.adapters.llm.errors import (
    LLMOverloadedError,
    LLMProviderError,
    LLMProviderUnavailableError,
    LLMRateLimitedError,
    LLMTimedOutError,
)
from app.domain.failure_policy import FailureKind, GiveUp, SendAgain, decide_after_a_failed_call

type Wait = Callable[[float], Awaitable[None]]
type FailedAttemptRecorder = Callable[[LLMProviderError], Awaitable[None]]

# Every other provider error would fail the same way if the request were sent again.
RETRIED_KIND_BY_ERROR_TYPE: dict[type[LLMProviderError], FailureKind] = {
    LLMRateLimitedError: FailureKind.RATE_LIMITED_OR_UNAVAILABLE,
    LLMProviderUnavailableError: FailureKind.RATE_LIMITED_OR_UNAVAILABLE,
    LLMTimedOutError: FailureKind.TIMED_OUT,
    LLMOverloadedError: FailureKind.OVERLOADED,
}
# Calls that failed together would otherwise all be sent again at the same instant.
LARGEST_JITTER_AS_A_SHARE_OF_THE_WAIT = 0.25

logger = logging.getLogger(__name__)


class RetriedCalls:
    """One instance serves every caller; it keeps nothing between two requests.

    It is not a provider wrapper, on purpose: the caller is told about every failed
    attempt, so it can record what each one used. The waits happen here, after the failed
    call has given its call slot back, so a waiting caller holds back no other call.
    """

    def __init__(self, wait: Wait) -> None:
        self._wait = wait

    async def make[Answer](
        self,
        make_call: Callable[[], Awaitable[Answer]],
        record_failed_attempt: FailedAttemptRecorder,
    ) -> Answer:
        """Returns the answer of the first call that succeeds.

        Every failed attempt is passed to `record_failed_attempt`, the last one included.
        When the policy gives up, the error of the last attempt is raised. An error that is
        not a provider error is a bug and is raised at once.
        """
        failures_by_kind: Counter[FailureKind] = Counter()
        while True:
            try:
                return await make_call()
            except LLMProviderError as provider_error:
                await record_failed_attempt(provider_error)
                last_error = provider_error
            decision = _decision_after(last_error, failures_by_kind)
            _log_the_failed_call(last_error, decision)
            if isinstance(decision, GiveUp):
                raise last_error
            await self._wait_with_jitter(decision.wait_seconds)

    async def _wait_with_jitter(self, seconds: float) -> None:
        if seconds == 0:
            return
        largest_jitter = seconds * LARGEST_JITTER_AS_A_SHARE_OF_THE_WAIT
        await self._wait(seconds + random.uniform(0, largest_jitter))


def _decision_after(
    provider_error: LLMProviderError, failures_by_kind: Counter[FailureKind]
) -> SendAgain | GiveUp:
    """Counts the failure under its kind and asks the policy what follows it."""
    kind = RETRIED_KIND_BY_ERROR_TYPE.get(type(provider_error), FailureKind.NOT_RETRIED)
    failures_by_kind[kind] += 1
    # A request is sent again only after a failure, so every call so far has failed.
    calls_made = failures_by_kind.total()
    return decide_after_a_failed_call(kind, failures_by_kind[kind], calls_made)


def _log_the_failed_call(provider_error: LLMProviderError, decision: SendAgain | GiveUp) -> None:
    kind_of_error = type(provider_error).__name__
    if isinstance(decision, GiveUp):
        logger.warning(
            "The LLM call failed (%s) and is not sent again: %s", kind_of_error, provider_error
        )
        return
    logger.warning(
        "The LLM call failed (%s) and is sent again after about %g seconds: %s",
        kind_of_error,
        decision.wait_seconds,
        provider_error,
    )
