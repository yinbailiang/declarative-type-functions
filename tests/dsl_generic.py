"""Negative case: a type function class must not be generic."""

from typing import TypeForm


class BadGeneric[T]:
    @classmethod
    def __class_getitem__[U](cls, args: TypeForm[U]) -> TypeForm[list[U]]:
        raise NotImplementedError
