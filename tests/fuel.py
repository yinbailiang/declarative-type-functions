"""Fuel test: a non-terminating type function must stop after 256 steps."""

from typing import cast, reveal_type

from dsl_loop import Loop

x = cast(Loop[int], None)
reveal_type(x)  # Any
