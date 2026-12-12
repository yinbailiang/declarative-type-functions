"""One type function per result shape, so every argument shape can be fed in.

The point is coverage of ``mypy.types`` nodes rather than of any particular
library: each of these is used as a pattern, as an argument and as a result.
"""

# pyright: reportInvalidTypeForm=false, reportUnknownParameterType=false

from typing import TypeForm

from declarativetypefunctions import TypeFormTuple

Zero = sentinel("Zero")


class Keep:
    """Identity: whatever shape goes in comes out."""

    @classmethod
    def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[T]:
        raise NotImplementedError


class Pair:
    """Two arguments in, one tuple out."""

    @classmethod
    def __class_getitem__[A, B](cls, args: TypeFormTuple[A, B]) -> TypeForm[tuple[A, B]]:
        raise NotImplementedError


class Swap:
    """Two arguments in, a union out (also covers ``UnionType`` results)."""

    @classmethod
    def __class_getitem__[A, B](cls, args: TypeFormTuple[A, B]) -> TypeForm[B | A]:
        raise NotImplementedError


class Wrap:
    """Variadic pattern in, tuple with one unpacked slot out."""

    @classmethod
    def __class_getitem__[*Ts](
        cls, args: TypeFormTuple[*Ts]
    ) -> TypeForm[tuple[*Ts]]:  # type: ignore[valid-type]
        raise NotImplementedError


class Front:
    """Variadic pattern in, fixed prefix plus the rest out."""

    @classmethod
    def __class_getitem__[A, *Rest](
        cls, args: TypeFormTuple[A, *Rest]
    ) -> TypeForm[tuple[A, *Rest]]:  # type: ignore[valid-type]
        raise NotImplementedError
