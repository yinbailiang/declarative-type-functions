"""Negative cases: this file is expected to report errors."""

from typing import cast, reveal_type

from dsl import Foreach

# ``Func`` must be bound to a type function; ``int`` is not one.
bad = cast(Foreach[int, str], None)
reveal_type(bad)  # Any
