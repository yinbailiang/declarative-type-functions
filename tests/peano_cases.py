"""Peano numeral cases: the comments record the expected ``reveal_type`` output."""

# pyright: reportInvalidTypeForm=false, reportUnknownVariableType=false
# ^ Add[N, M] 只在 mypy 插件语义下成立；pyright 尚不把 sentinel 当类型。

from typing import cast, reveal_type

from peano import N0, N1, N2, N3, N5, Add, Mul

# Zero stays zero, and the second operand is returned unchanged at the base case.
reveal_type(cast(Add[N0, N0], None))  # Zero
reveal_type(cast(Add[N0, N2], None))  # 2 = Succ[Succ[Zero]]
reveal_type(cast(Add[N2, N0], None))  # 2 = Succ[Succ[Zero]]

# Recursion on the first operand: 2 + 3 = 5.
reveal_type(cast(Add[N2, N3], None))  # 5

# Multiplication is Add in the result template: 2 * 3 = 6.
reveal_type(cast(Mul[N2, N3], None))  # 6
reveal_type(cast(Mul[N5, N0], None))  # Zero

# Nested applications evaluate inside other applications.
reveal_type(cast(Add[Mul[N2, N2], N1], None))  # 5
