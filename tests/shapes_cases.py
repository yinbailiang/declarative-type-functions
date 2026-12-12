"""Argument-shape matrix: the comments record the expected ``reveal_type`` output."""

# pyright: reportInvalidTypeForm=false

from typing import Literal, Never, cast, reveal_type

from shapes import Front, Keep, Pair, Swap, Wrap, Zero

# Basic instances and generics through the identity type function.
reveal_type(cast(Keep[int], None))  # int
reveal_type(cast(Keep[list[int]], None))  # list[int]
reveal_type(cast(Keep[dict[str, list[int]]], None))  # dict[str, list[int]]

# Tuple and union arguments survive unchanged.
reveal_type(cast(Keep[tuple[int, str]], None))  # tuple[int, str]
reveal_type(cast(Keep[int | str], None))  # int | str

# Special forms: a literal, an uninhabited type, and a sentinel.
reveal_type(cast(Keep[Literal[1]], None))  # Literal[1]
reveal_type(cast(Keep[Never], None))  # Never
reveal_type(cast(Keep[Zero], None))  # Zero

# Result shapes: tuple, union, and tuple with an unpacked tail.
reveal_type(cast(Pair[int, str], None))  # tuple[int, str]
reveal_type(cast(Swap[bool, str], None))  # str | bool
reveal_type(cast(Wrap[int, str], None))  # tuple[int, str]
reveal_type(cast(Front[int, str, bytes], None))  # tuple[int, str, bytes]
reveal_type(cast(Front[bool], None))  # tuple[bool]

# Shapes compose: an application as an argument of another application.
reveal_type(cast(Wrap[Pair[int, str], bool], None))  # tuple[tuple[int, str], bool]
reveal_type(cast(Pair[Keep[int], Swap[bool, str]], None))  # tuple[int, str | bool]
