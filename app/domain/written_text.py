"""The rule for a text the model wrote that something else is built on."""

from typing import Annotated

from pydantic import AfterValidator, Field


def _refuse_a_text_with_no_words(text: str) -> str:
    if not text.strip():
        raise ValueError("The text has no words")
    return text


# A validator and not a pattern on the field: a pattern would go into the schema the model
# is given, and this rule is for the code to check.
TextWithWords = Annotated[str, Field(min_length=1), AfterValidator(_refuse_a_text_with_no_words)]
