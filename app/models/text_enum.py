"""A column type that stores a string enum as plain text and reads it back as the enum."""

from enum import StrEnum

from sqlalchemy import Dialect, Text
from sqlalchemy.types import TypeDecorator


class TextEnum[EnumMember: StrEnum](TypeDecorator[EnumMember]):
    """Keeps the column a text column, so a new enum value never needs a type migration."""

    impl = Text
    cache_ok = True

    def __init__(self, enum_class: type[EnumMember]) -> None:
        super().__init__()
        self.enum_class = enum_class

    def process_bind_param(self, value: EnumMember | None, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return value.value

    def process_result_value(self, value: str | None, dialect: Dialect) -> EnumMember | None:
        if value is None:
            return None
        return self.enum_class(value)


def sql_list_of_values(enum_class: type[StrEnum]) -> str:
    """The values of the enum as a quoted SQL list, for a check constraint on a text column."""
    return ", ".join(f"'{member.value}'" for member in enum_class)
