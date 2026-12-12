"""Conditional cases: the comments record the expected ``reveal_type`` output."""

# pyright: reportInvalidTypeForm=false, reportUnknownVariableType=false
# ^ 谓词/分支只在 mypy 插件语义下成立；pyright 尚不把 sentinel 当类型。

from typing import cast, reveal_type

from cond import N0, N1, N2, Eq, If, IsZero

# Predicates answer with boolean literal types.
reveal_type(cast(IsZero[N0], None))  # Literal[True]
reveal_type(cast(IsZero[N2], None))  # Literal[False]

# Structural equality recurses one Succ layer at a time.
reveal_type(cast(Eq[N1, N2], None))  # Literal[False]
reveal_type(cast(Eq[N2, N2], None))  # Literal[True]

# A predicate is an argument, so it is evaluated before the branch is chosen.
reveal_type(cast(If[IsZero[N0], int, str], None))  # int
reveal_type(cast(If[IsZero[N2], int, str], None))  # str
reveal_type(cast(If[Eq[N1, N2], int, str], None))  # str
reveal_type(cast(If[Eq[N1, N1], int, str], None))  # int
