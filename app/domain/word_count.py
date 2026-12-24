"""How the service counts the words of a text."""


def count_words(text: str) -> int:
    """Counts runs of characters separated by whitespace, code and headings included.

    The simplest rule a client can check by hand. It is the one count the service uses,
    for the word limit and for the reported `word_count`.
    """
    return len(text.split())
