"""A decorator that logs when a piece of work starts and how it ended."""

import functools
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

from app.adapters.llm.call_clock import milliseconds_since


def traced[**Parameters, Result](
    name_of_the_work: str,
) -> Callable[
    [Callable[Parameters, Awaitable[Result]]],
    Callable[Parameters, Coroutine[Any, Any, Result]],
]:
    """Logs `<name> started`, then `<name> finished in N ms` or what stopped it and when.

    For the uniform lines only. A line that needs a value from inside the function, such
    as the number of steps of a plan, is written there in plain sight.
    """

    def with_the_lines(
        work: Callable[Parameters, Awaitable[Result]],
    ) -> Callable[Parameters, Coroutine[Any, Any, Result]]:
        # Named after the module of the work, so the line reads as written by it.
        logger = logging.getLogger(work.__module__)

        @functools.wraps(work)
        async def traced_work(*args: Parameters.args, **kwargs: Parameters.kwargs) -> Result:
            started_at = time.perf_counter()
            logger.info("%s started", name_of_the_work)
            try:
                result = await work(*args, **kwargs)
            except BaseException as error:
                # A cancellation is not an `Exception`, and it is logged here like any
                # other end. Why the work stopped is logged by whoever handles the error.
                logger.info(
                    "%s stopped by %s after %d ms",
                    name_of_the_work,
                    type(error).__name__,
                    milliseconds_since(started_at),
                )
                raise
            logger.info("%s finished in %d ms", name_of_the_work, milliseconds_since(started_at))
            return result

        return traced_work

    return with_the_lines
