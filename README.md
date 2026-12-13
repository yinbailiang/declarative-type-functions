# Declarative type functions (DTF) prototype

A mypy plugin implementing the design in
[`pep-type-functions-draft.md`](pep-type-functions-draft.md) (Chinese working
copy: [`pep-type-functions-draft.zh.md`](pep-type-functions-draft.zh.md)).

The package is distributed as `declarative-type-functions`; the import package
is `declarativetypefunctions`. Prebuilt wheels and source archives are
published in the [releases](https://github.com/yinbailiang/DeclarativeTypeFunctions/releases).

## Examples and implementation

- [pyright-dtf](https://github.com/yinbailiang/pyright-dtf) — structural
  matching and evaluation inside Pyright; current reference implementation
- [pyfunctional](https://github.com/yinbailiang/pyfunctional) — runnable DTF
  examples (`TypeEq`, `MakeIndexSquence`, `IMap`, `Enumerate`, `Select`, Peano
  arithmetic, tuple operations, and runtime/static alignment)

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
- `tests/` — fixtures and cases (`cases.py`, `peano_cases.py`, `cond_cases.py`
  and `shapes_cases.py` are the positive suites; `errors*.py` and `fuel.py` are
  expected to fail). `peano.py` / `cond.py` / `shapes.py` hold the type
  functions they exercise: numerals, predicates, and one function per result
  shape.
- `pep-type-functions-draft.md` / `.zh.md` — the PEP draft (English / Chinese
  working copies)
- `pep-type-functions-draft.rst` — the same draft in PEP 12 form, regenerated
  with `python tools/md2rst.py pep-type-functions-draft.md
  pep-type-functions-draft.rst`

## Limitations

- Templates come from the syntactic return annotation; mypy still checks that
  annotation itself, so recursive templates such as `*Foreach[...]` need
  `# type: ignore[valid-type]` (a core implementation would exempt templates).
- Type function classes must not be generic (that part is normative). Living in
  an imported module is a prototype limitation only: a core implementation would
  defer the annotation instead.
- Recursion is bounded by 256 application steps.
- A generic function such as `def choose[*Ts](*xs: *Ts) -> Unions[*Ts]` keeps
  the application open in its signature. The plugin re-evaluates it from the
  call-site hook once inference has supplied concrete arguments, so calls
  yield the real result (`int | float | str`) instead of an opaque node.
  mypy does not let a plugin observe substitution itself, so the same
  substitution written elsewhere (a variable annotation, a class body) stays
  opaque. Set `DECLARATIVE_TYPE_FUNCTIONS_DEBUG=1` to trace evaluation; every
  give-up is reported as `degraded #N: <reason>` so a new gap is visible
  instead of only showing up as an opaque node.
