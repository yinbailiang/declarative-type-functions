"""Use cases: the comments record the expected ``reveal_type`` output."""

# pyright: reportInvalidTypeForm=false
# ^ *App[...] 与 *Ts 展开只在 mypy 插件语义下成立。

from typing import cast, reveal_type

from dsl import Foreach, Lists, ToList

a = cast(ToList[int], None)
reveal_type(a)  # list[int]

b = cast(ToList[tuple[int, str]], None)
reveal_type(b)  # list[tuple[int, str]]

c = cast(Foreach[ToList, int, str], None)
reveal_type(c)  # tuple[list[int], list[str]]

d = cast(Foreach[ToList, int, str, bytes], None)
reveal_type(d)  # tuple[list[int], list[str], list[bytes]]

e = cast(Foreach[ToList], None)
reveal_type(e)  # tuple[()]

f = cast(Lists[int, str], None)
reveal_type(f)  # tuple[list[int], list[str]]

g = cast(tuple[*Foreach[ToList, int, str]], None)
reveal_type(g)  # tuple[list[int], list[str]]

# Nested applications evaluate inside other generic types.
h = cast(list[Foreach[ToList, int, str]], None)
reveal_type(h)  # list[tuple[list[int], list[str]]]


# An application whose arguments are still open stays opaque instead of
# collapsing to Any.
def open_application[*Ts](x: Foreach[ToList, *Ts]) -> None:
    reveal_type(x)
