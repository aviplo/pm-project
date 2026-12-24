"""The body of a refused request."""

from pydantic import BaseModel


class ErrorMessage(BaseModel):
    # One sentence that says why the request was refused.
    detail: str
