"""A non-terminating type function, used by the fuel test."""

from typing import TypeForm

from declarativetypefunctions import TypeFunction  # noqa: F401  # pyright: ignore[reportUnusedImport]


class Loop:
    @classmethod
    def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[Loop[T]]:
        raise NotImplementedError
