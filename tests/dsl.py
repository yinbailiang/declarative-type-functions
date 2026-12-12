"""Example type functions used by the test cases."""

# pyright: reportInvalidTypeForm=false, reportUnknownParameterType=false
# ^ 类型函数语义由 mypy 插件提供，pyright 不认识 Func[A] 与 *App[...]。

from typing import Any, Never, TypeForm, overload

from declarativetypefunctions import TypeFormTuple, TypeFunction


class ToList:
    @classmethod
    def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[list[T]]:
        return list[T]

class ToUnion:
    @classmethod
    def __class_getitem__[T1, T2](cls, args: TypeFormTuple[T1, T2]) -> TypeForm[T1 | T2]:
        raise NotImplementedError

class Foreach:
    @overload
    @classmethod
    def __class_getitem__[Func: TypeFunction, First, *Rest](
        cls, args: TypeFormTuple[Func, First, *Rest]
    ) -> TypeForm[tuple[Func[First], *Foreach[Func, *Rest]]]: ...  # type: ignore[valid-type]

    @overload
    @classmethod
    def __class_getitem__[Func: TypeFunction](
        cls, args: TypeForm[Func]
    ) -> TypeForm[tuple[()]]: ...

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


type Lists[*Ts] = Foreach[ToList, *Ts]


class Fold:
    @overload
    @classmethod
    def __class_getitem__[Func: TypeFunction, First, Second, *Rest](
        cls, args: TypeFormTuple[Func, First, Second, *Rest]
    ) -> TypeForm[Fold[Func, Func[First, Second], *Rest]]: ...  # type: ignore[valid-type]

    @overload
    @classmethod
    def __class_getitem__[Func: TypeFunction, Last](
        cls, args: TypeFormTuple[Func, Last]
    ) -> TypeForm[Last]: ...

    @overload
    @classmethod
    def __class_getitem__[Func: TypeFunction](cls, args: TypeForm[Func]) -> TypeForm[Never]: ...

    @classmethod
    def __class_getitem__(cls, args: Any) -> Any:
        raise NotImplementedError


type Unions[*Ts] = Fold[ToUnion, *Ts]