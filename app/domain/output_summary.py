"""What the model writes when it is asked to summarize the output of a step."""

from pydantic import BaseModel

from app.domain.written_text import TextWithWords


class OutputSummary(BaseModel):
    content: TextWithWords
