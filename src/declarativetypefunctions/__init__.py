"""Runtime support for type functions (PEP 9999 draft).

The names below are understood by the accompanying mypy plugin
(``declarativetypefunctions.plugin``). They carry no runtime behaviour of
their own: a **type function** is any class whose ``__class_getitem__``
overloads return ``TypeForm[R]``; the checker, not the runtime, evaluates the
result of a subscription.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Protocol, TypeForm

__all__ = ["TypeFormTuple", "TypeFunction"]


class TypeFunction(Protocol):
    """A documentation convention, **not** part of the standard.

    Any object whose ``__class_getitem__`` returns ``TypeForm`` can act as the
    bound of an applied type variable; checkers recognise that structure, not
    this name.
    """

    @classmethod
    def __class_getitem__(cls, args: Any) -> TypeForm[Any]: ...


class TypeFormTuple[*Ts](Protocol):
    """The argument list of a type function, as a tuple of type forms.

    Stands in for the ``typing.TypeFormTuple`` special form this PEP adds
    (a sibling of ``TypeForm``); the ``typing_extensions`` / ``typing``
    spelling is what the proposal standardises.

    Used only in the ``args`` pattern of a type function overload::

        @classmethod
        def __class_getitem__[Func, First, *Rest](
            cls, args: TypeFormTuple[Func, First, *Rest]
        ) -> TypeForm[...]: ...

    With concrete arguments it is transparent: ``TypeFormTuple[int, str]`` is
    equivalent to ``tuple[TypeForm[int], TypeForm[str]]``. With open arguments
    it stays opaque and acts as a pattern.
    """

    def __iter__(self) -> Iterator[Any]: ...


class _TypeFunctionApplication[Fn, Args]:  # pyright: ignore[reportUnusedClass]
    """Internal IR: a type function application that is not yet evaluated.

    The plugin uses this node to keep applications with open arguments opaque
    instead of erasing them to ``Any``. It is an implementation detail and
    must not be used in source code.
    """
