"""Peano numerals: ``Zero``/``Succ[N]`` as data, ``Add``/``Mul`` as type functions."""

# pyright: reportInvalidTypeForm=false, reportUnknownParameterType=false, reportOverlappingOverload=false
# ^ 类型函数语义由 mypy 插件提供，pyright 不认识 Add[N, M]。此外 pyright 尚不把
#   sentinel 当类型，因此两个重载的模式看起来重叠。

from typing import Any, TypeForm, overload

from declarativetypefunctions import TypeFormTuple

# A sentinel is a singleton *value* that is also usable as a type (PEP 661).
Zero = sentinel("Zero")


class Succ[N]: ...


class Add:
    """Recurses on the first operand, so one step is spent per ``Succ``."""

    @overload
    @classmethod
    def __class_getitem__[M](cls, args: TypeFormTuple[Zero, M]) -> TypeForm[M]: ...

    @overload
    @classmethod
    def __class_getitem__[N, M](
        cls, args: TypeFormTuple[Succ[N], M]
    ) -> TypeForm[Succ[Add[N, M]]]: ...  # type: ignore[valid-type]

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


class Mul:
    """Needs nothing new: its result template calls ``Add``."""

    @overload
    @classmethod
    def __class_getitem__[M](cls, args: TypeFormTuple[Zero, M]) -> TypeForm[Zero]: ...

    @overload
    @classmethod
    def __class_getitem__[N, M](
        cls, args: TypeFormTuple[Succ[N], M]
    ) -> TypeForm[Add[M, Mul[N, M]]]: ...  # type: ignore[valid-type]

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


type N0 = Zero
type N1 = Succ[N0]
type N2 = Succ[N1]
type N3 = Succ[N2]
type N4 = Succ[N3]
type N5 = Succ[N4]
