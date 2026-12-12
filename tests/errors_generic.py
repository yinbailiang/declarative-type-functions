"""Negative case: a generic class cannot be a type function class."""

from typing import cast, reveal_type

from dsl_generic import BadGeneric

x = cast(BadGeneric[int], None)
reveal_type(x)  # Any
