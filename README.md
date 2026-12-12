# Declarative type functions (prototype)

A mypy plugin implementing the design in
[`pep-type-functions-draft.md`](pep-type-functions-draft.md) (Chinese working
copy: [`pep-type-functions-draft.zh.md`](pep-type-functions-draft.zh.md)).

A **type function** is any class whose `__class_getitem__` overloads return
`TypeForm[R]`. In a type position, `C[X1, ..., Xn]` is replaced by `R` after the
pattern bindings are substituted:

```python
class ToList:
    @classmethod
    def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[list[T]]: ...

x: ToList[int]   # list[int]
```

## Quick start

Requires Python 3.15 and [uv](https://docs.astral.sh/uv/).

```console
uv sync
uv run mypy tests/cases.py
uv run pyright
uv run ruff check
```

## Layout

- `src/declarativetypefunctions/` — the plugin and its runtime helpers
- `tests/` — fixtures and cases (`cases.py` is the positive suite; `errors*.py`
  and `fuel.py` are expected to fail)
- `pep-type-functions-draft.md` / `.zh.md` — the PEP draft

## Limitations

- Templates come from the syntactic return annotation; mypy still checks that
  annotation itself, so recursive templates such as `*Foreach[...]` need
  `# type: ignore[valid-type]` (a core implementation would exempt templates).
- Type function classes must live in an imported module and must not be
  generic.
- Recursion is bounded by 256 application steps.
