"""Predicates and conditionals: ``If[IsZero[N], A, B]``.

A predicate is a type function returning ``Literal[True]``/``Literal[False]``,
and ``If`` selects a branch from that literal. Because a predicate is passed as
an *argument*, it is evaluated before the outer application is matched.
"""

# pyright: reportInvalidTypeForm=false, reportUnknownParameterType=false, reportOverlappingOverload=false
# ^ 类型函数语义由 mypy 插件提供；pyright 尚不把 sentinel 当类型，因此两个重载看起来重叠。

from typing import Any, Literal, TypeForm, overload

from declarativetypefunctions import TypeFormTuple

Zero = sentinel("Zero")


class Succ[N]: ...


class IsZero:
    @overload
    @classmethod
    def __class_getitem__(cls, args: TypeForm[Zero]) -> TypeForm[Literal[True]]: ...

    @overload
    @classmethod
    def __class_getitem__[N](cls, args: TypeForm[Succ[N]]) -> TypeForm[Literal[False]]: ...

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


class Eq:
    """Structural equality, one ``Succ`` layer at a time."""

    @overload
    @classmethod
    def __class_getitem__(cls, args: TypeFormTuple[Zero, Zero]) -> TypeForm[Literal[True]]: ...

    @overload
    @classmethod
    def __class_getitem__[N](
        cls, args: TypeFormTuple[Succ[N], Zero]
    ) -> TypeForm[Literal[False]]: ...

    @overload
    @classmethod
    def __class_getitem__[M](
        cls, args: TypeFormTuple[Zero, Succ[M]]
    ) -> TypeForm[Literal[False]]: ...

    @overload
    @classmethod
    def __class_getitem__[N, M](
        cls, args: TypeFormTuple[Succ[N], Succ[M]]
    ) -> TypeForm[Eq[N, M]]: ...  # type: ignore[valid-type]

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


class If:
    @overload
    @classmethod
    def __class_getitem__[A, B](
        cls, args: TypeFormTuple[Literal[True], A, B]
    ) -> TypeForm[A]: ...

    @overload
    @classmethod
    def __class_getitem__[A, B](
        cls, args: TypeFormTuple[Literal[False], A, B]
    ) -> TypeForm[B]: ...

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


type N0 = Zero
type N1 = Succ[N0]
type N2 = Succ[N1]
