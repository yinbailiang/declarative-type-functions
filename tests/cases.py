"""Use cases: the comments record the expected ``reveal_type`` output."""

# pyright: reportInvalidTypeForm=false
# ^ *App[...] 与 *Ts 展开只在 mypy 插件语义下成立。

from typing import cast, reveal_type

from dsl import Fold, Foreach, Lists, ToList, ToUnion, Unions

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

# Binary type functions work as ordinary two-argument applications.
u = cast(ToUnion[int, str], None)
reveal_type(u)  # int | str

# Fold reduces left: Func[First, Second] then Func[..., Next].
v = cast(Fold[ToUnion, int, str], None)
reveal_type(v)  # int | str

w = cast(Fold[ToUnion, int, str, bytes], None)
reveal_type(w)  # int | str | bytes

# The same fold behind a lazy alias.
t = cast(Unions[int, str], None)
reveal_type(t)  # int | str

s = cast(Unions[int, str, bytes], None)
reveal_type(s)  # int | str | bytes


# An application whose arguments are still open stays opaque instead of
# collapsing to Any.
def open_application[*Ts](x: Foreach[ToList, *Ts]) -> None:
    reveal_type(x)
