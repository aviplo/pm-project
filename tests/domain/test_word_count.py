"""The word count of a result: what the service reports and checks against `max_words`."""

import pytest

from app.domain.word_count import count_words


@pytest.mark.parametrize(
    ("text", "expected_count"),
    [
        pytest.param("Python is easy to read.", 5, id="plain words"),
        pytest.param("one  two\tthree\n\nfour", 4, id="any run of whitespace separates words"),
        pytest.param("# Which language\n\nPick one.", 5, id="a heading mark counts as a word"),
        pytest.param("Try this:\n```python\nprint('hi')\n```", 5, id="code is counted too"),
        pytest.param("  padded  ", 1, id="whitespace around the text adds nothing"),
        pytest.param("", 0, id="an empty text"),
        pytest.param(" \n\t ", 0, id="only whitespace"),
    ],
)
def test_words_are_runs_of_characters_separated_by_whitespace(
    text: str, expected_count: int
) -> None:
    assert count_words(text) == expected_count
