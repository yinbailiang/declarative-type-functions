"""mypy plugin for type functions (PEP 9999 draft).

A **type function** is a class whose ``__class_getitem__`` overloads return
``TypeForm[R]``. In a type expression, a subscription of such a class

    C[X1, ..., Xn]

denotes the payload ``R`` of the selected overload after substituting the
pattern bindings. Evaluation is *ground*: an application is evaluated only
when every argument is concrete; applications with open arguments stay opaque.

The ``args`` parameter of a type function overload is a pattern:

* ``TypeForm[T]``  - one subscription argument, bound to ``T``;
* ``TypeFormTuple[T1, ..., Tn]`` - the argument list, bound slot by slot.

Inside the result template ``R``:

* ``F[A]`` applies the type function bound to ``F`` (a class or a type
  variable whose bound is ``TypeFunction``);
* ``tuple[A, *T, B]`` splices ``T`` after evaluating it, recursively flattening
  nested tuples and applications.

The runtime names live in ``declarativetypefunctions``; the internal
``_TypeFunctionApplication`` node keeps unevaluated applications opaque and is
never meant to be written by hand.
"""

from __future__ import annotations

import ast
import atexit
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol, cast

from mypy.fastparse import parse_type_comment
from mypy.nodes import (
    Context,
    Decorator,
    FuncDef,
    OverloadedFuncDef,
    PlaceholderNode,
    TypeAlias,
    TypeInfo,
    TypeVarExpr,
    Var,
)
from mypy.options import Options
from mypy.plugin import (
    AnalyzeTypeContext,
    ClassDefContext,
    FunctionContext,
    MethodContext,
    Plugin,
    ReportConfigContext,
)
from mypy.type_visitor import TypeTranslator
from mypy.types import (
    AnyType,
    CallableType,
    Instance,
    LiteralType,
    RawExpressionType,
    TupleType,
    Type,
    TypeAliasType,
    TypeOfAny,
    TypeType,
    TypeVarId,
    TypeVarTupleType,
    TypeVarType,
    UnboundType,
    UninhabitedType,
    UnionType,
    UnpackType,
    get_proper_type,
)

PACKAGE = "declarativetypefunctions"
TYPEFORM_TUPLE_FULLNAME = f"{PACKAGE}.TypeFormTuple"
APPLICATION_FULLNAME = f"{PACKAGE}._TypeFunctionApplication"

MAX_APPLICATION_STEPS = 256

DEBUG = bool(os.environ.get("DECLARATIVE_TYPE_FUNCTIONS_DEBUG"))

_MISSING: Any = object()


def _find_class(
    tree: ast.Module, fullname: str, module_name: str
) -> ast.ClassDef | None:
    """Locate the class definition for ``fullname`` in its module's AST."""
    prefix = f"{module_name}."
    qualname = fullname.removeprefix(prefix)
    body: list[ast.stmt] = list(tree.body)
    found: ast.ClassDef | None = None
    for part in qualname.split("."):
        found = next(
            (n for n in body if isinstance(n, ast.ClassDef) and n.name == part), None
        )
        if found is None:
            return None
        body = list(found.body)
    return found


def _log(*args: object) -> None:
    if DEBUG:
        print(*args, file=sys.stderr)


# Reasons an evaluation gave up, counted so that a new gap shows up in the
# summary instead of only as an opaque node in a revealed type.
_DEGRADED: dict[str, int] = {}


def _degrade(reason: str) -> None:
    """Record why an evaluation gave up.

    ``mypy`` finishes with ``os._exit``, which skips ``atexit`` handlers, so each
    occurrence is also reported as it happens; the summary only shows up when
    mypy is driven in-process.
    """
    if not DEBUG:
        return
    count = _DEGRADED.get(reason, 0) + 1
    _DEGRADED[reason] = count
    print(f"degraded #{count}: {reason}", file=sys.stderr)


def _report_degraded() -> None:
    if not _DEGRADED:
        return
    total = sum(_DEGRADED.values())
    print(
        f"declarative-type-functions: {total} degraded evaluation(s)", file=sys.stderr
    )
    for reason, count in sorted(_DEGRADED.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"  {count:4d} x {reason}", file=sys.stderr)


# ---------------------------------------------------------------------------
# signatures
# ---------------------------------------------------------------------------


def _func_of(item: object) -> FuncDef | None:
    if isinstance(item, Decorator):
        return item.func
    if isinstance(item, FuncDef):
        return item
    return None


def _ret_type_of(fn: FuncDef) -> Type | None:
    ct = fn.type
    return ct.ret_type if isinstance(ct, CallableType) else None


def _is_typeform_return(t: Type) -> bool:
    p = get_proper_type(t)
    if isinstance(p, TypeType):
        return p.is_type_form
    # Signatures that are not analyzed yet; only used for recognition.
    return isinstance(p, UnboundType) and p.name.split(".")[-1] == "TypeForm"


def _typeform_overloads(info: TypeInfo) -> list[FuncDef]:
    sym = info.names.get("__class_getitem__")
    if sym is None or isinstance(sym.node, PlaceholderNode):
        return []
    node = sym.node
    if isinstance(node, OverloadedFuncDef):
        out: list[FuncDef] = []
        for item in node.items:
            fn = _func_of(item)
            if fn is None:
                continue
            ret = _ret_type_of(fn)
            if ret is not None and _is_typeform_return(ret):
                out.append(fn)
        return out
    fn = _func_of(node)
    if fn is not None:
        ret = _ret_type_of(fn)
        if ret is not None and _is_typeform_return(ret):
            return [fn]
    return []


def _is_typefunction(info: TypeInfo) -> bool:
    return bool(_typeform_overloads(info))


def _defines_typeform_hook(info: TypeInfo) -> bool:
    """Whether the class body declares a ``TypeForm``-returning ``__class_getitem__``.

    Used at class-definition time, when signatures may not be analyzed yet.
    """
    for stmt in info.defn.defs.body:
        candidates: list[FuncDef] = []
        if isinstance(stmt, OverloadedFuncDef):
            for item in stmt.items:
                fn = _func_of(item)
                if fn is not None:
                    candidates.append(fn)
        else:
            fn = _func_of(stmt)
            if fn is not None:
                candidates.append(fn)
        for fn in candidates:
            if fn.name != "__class_getitem__":
                continue
            unanalyzed = getattr(fn, "unanalyzed_type", None)
            if isinstance(unanalyzed, CallableType) and _is_typeform_return(
                unanalyzed.ret_type
            ):
                return True
            ret = _ret_type_of(fn)
            if ret is not None and _is_typeform_return(ret):
                return True
    return False


def _signatures_ready(info: TypeInfo) -> bool:
    """All type function overloads have analyzed ``TypeForm[...]`` returns."""
    overloads = _typeform_overloads(info)
    if not overloads:
        return False
    for fn in overloads:
        ret = _ret_type_of(fn)
        if ret is None:
            return False
        p = get_proper_type(ret)
        if not isinstance(p, TypeType) or not p.is_type_form:
            return False
    return True


def _pattern_slots(fn: FuncDef) -> list[Type] | None:
    """The pattern slots declared by ``args``, or ``None`` if not a pattern."""
    ct = fn.type
    if not isinstance(ct, CallableType) or len(ct.arg_types) < 2:
        return None
    p = get_proper_type(ct.arg_types[1])  # arg 0 is ``cls``
    if isinstance(p, TypeType) and p.is_type_form:
        return [p.item]
    if isinstance(p, Instance) and p.type.fullname == TYPEFORM_TUPLE_FULLNAME:
        return list(p.args)
    if isinstance(p, TupleType):
        # An all-concrete pattern is made transparent to ``tuple[TypeForm[...]]``
        # by the ``TypeFormTuple`` hook; unwrap it back into slots.
        slots: list[Type] = []
        for item in p.items:
            q = get_proper_type(item)
            if not (isinstance(q, TypeType) and q.is_type_form):
                return None
            slots.append(q.item)
        return slots
    return None


# ---------------------------------------------------------------------------
# binding and substitution
# ---------------------------------------------------------------------------


class _Binding:
    __slots__ = ("tuples", "tuples_by_name", "types", "types_by_name")

    def __init__(self) -> None:
        self.types: dict[str, Type] = {}
        self.tuples: dict[str, list[Type]] = {}
        self.types_by_name: dict[str, Type] = {}
        self.tuples_by_name: dict[str, list[Type]] = {}

    def copy(self) -> _Binding:
        out = _Binding()
        out.types = dict(self.types)
        out.tuples = dict(self.tuples)
        out.types_by_name = dict(self.types_by_name)
        out.tuples_by_name = dict(self.tuples_by_name)
        return out


class _Substitution(TypeTranslator):
    def __init__(self, binding: _Binding, fallback: Instance) -> None:
        super().__init__()
        self.binding = binding
        self.fallback = fallback

    def visit_type_var(self, t: TypeVarType) -> Type:
        return self.binding.types.get(t.fullname, t)

    def visit_unpack_type(self, t: UnpackType) -> Type:
        inner = get_proper_type(t.type)
        if isinstance(inner, TypeVarTupleType) and inner.fullname in self.binding.tuples:
            return UnpackType(TupleType(self.binding.tuples[inner.fullname], self.fallback))
        return super().visit_unpack_type(t)

    def visit_type_alias_type(self, t: TypeAliasType) -> Type:
        # Alias targets are expanded explicitly by the evaluator.
        return t


def _bind_alias_vars(alias: TypeAlias | None, args: list[Type]) -> _Binding:
    binding = _Binding()
    if alias is None:
        return binding
    idx = alias.tvar_tuple_index
    if idx is None:
        for tv, arg in zip(alias.alias_tvars, args):
            if isinstance(tv, TypeVarType):
                binding.types[tv.fullname] = arg
                binding.types_by_name[tv.name] = arg
        return binding
    for tv, arg in zip(alias.alias_tvars[:idx], args[:idx]):
        if isinstance(tv, TypeVarType):
            binding.types[tv.fullname] = arg
            binding.types_by_name[tv.name] = arg
    tvt = alias.alias_tvars[idx]
    if isinstance(tvt, TypeVarTupleType):
        binding.tuples[tvt.fullname] = args[idx:]
        binding.tuples_by_name[tvt.name] = args[idx:]
    return binding


def _bind_slot(pattern: Type, actual: Type, binding: _Binding) -> bool:
    p = get_proper_type(pattern)
    a = get_proper_type(actual)
    if isinstance(p, TypeVarType):
        if _is_typefunction_bound(p.upper_bound) and not (
            isinstance(a, Instance) and _is_typefunction(a.type)
        ):
            return False
        previous = binding.types.get(p.fullname)
        if previous is None:
            binding.types[p.fullname] = actual
            binding.types_by_name[p.name] = actual
            return True
        return get_proper_type(previous) == a
    if isinstance(p, Instance) and isinstance(a, Instance):
        # Structural pattern: ``Succ[N]`` binds ``N`` inside an argument.
        if p.type is not a.type or len(p.args) != len(a.args):
            return False
        return all(_bind_slot(ps, ar, binding) for ps, ar in zip(p.args, a.args))
    if isinstance(p, TupleType) and isinstance(a, TupleType):
        if len(p.items) != len(a.items):
            return False
        return all(_bind_slot(ps, ar, binding) for ps, ar in zip(p.items, a.items))
    # Compare expanded forms: a pattern written with a plain class must still
    # match an argument spelled through an alias.
    return p == a


def _match(slots: list[Type], args: list[Type], binding: _Binding) -> bool:
    if not slots:
        return not args
    slot = slots[0]
    p = get_proper_type(slot)
    if isinstance(p, UnpackType):
        inner = get_proper_type(p.type)
        if isinstance(inner, TupleType):  # ``*tuple[A, B]`` inside a pattern
            return _match(list(inner.items) + slots[1:], args, binding)
        if isinstance(inner, TypeVarTupleType):
            tail = slots[1:]
            if len(args) < len(tail):
                return False
            if tail and not _match(tail, args[len(args) - len(tail) :], binding):
                return False
            binding.tuples[inner.fullname] = args[: len(args) - len(tail)]
            binding.tuples_by_name[inner.name] = binding.tuples[inner.fullname]
            return True
        return False
    if not args:
        return False
    if not _bind_slot(slot, args[0], binding):
        return False
    return _match(slots[1:], args[1:], binding)


# ---------------------------------------------------------------------------
# small type helpers
# ---------------------------------------------------------------------------


def _is_open(t: Type) -> bool:
    p = get_proper_type(t)
    if isinstance(p, (TypeVarType, TypeVarTupleType)):
        return True
    if isinstance(p, UnpackType):
        # Only a finite tuple can be flattened; ``*tuple[Any, ...]`` and
        # ``*Ts`` have unknown length and stay open.
        return not isinstance(get_proper_type(p.type), TupleType)
    if isinstance(p, AnyType):
        return p.type_of_any in (TypeOfAny.special_form, TypeOfAny.from_error)
    if isinstance(p, Instance):
        return any(_is_open(a) for a in p.args)
    if isinstance(p, TupleType):
        return any(_is_open(i) for i in p.items)
    if isinstance(p, UnionType):
        return any(_is_open(i) for i in p.items)
    return False


def _flatten_args(args: list[Type]) -> list[Type]:
    out: list[Type] = []
    for a in args:
        p = get_proper_type(a)
        if isinstance(p, UnpackType):
            inner = get_proper_type(p.type)
            if isinstance(inner, TupleType):
                out.extend(inner.items)
                continue
        out.append(a)
    return out


def _analyze_arg(ctx: _EvalContext, arg: Type) -> Type:
    if isinstance(arg, UnpackType):
        # ``allow_unpack`` is a mypy-internal flag without a public type.
        analyser: Any = ctx.api
        old = getattr(analyser, "allow_unpack", None)
        if old is not None:
            analyser.allow_unpack = True
        try:
            return analyser.analyze_type(arg)
        finally:
            if old is not None:
                analyser.allow_unpack = old
    return ctx.api.analyze_type(arg)


def _class_type(info: TypeInfo) -> Instance:
    fixed = [tv for tv in info.defn.type_vars if isinstance(tv, TypeVarType)]
    variadic = any(isinstance(tv, TypeVarTupleType) for tv in info.defn.type_vars)
    if variadic:
        return Instance(info, [AnyType(TypeOfAny.special_form)])
    return Instance(info, [AnyType(TypeOfAny.from_omitted_generics) for _ in fixed])


def _is_typefunction_bound(t: Type | None) -> bool:
    """Whether a bound licenses applying the type variable (structural check)."""
    if t is None:
        return False
    p = get_proper_type(t)
    if isinstance(p, Instance):
        # Any class or protocol with a TypeForm-returning __class_getitem__.
        if _is_typefunction(p.type):
            return True
        return p.type.fullname.endswith(".TypeFunction")
    return isinstance(p, UnboundType) and p.name.split(".")[-1] == "TypeFunction"


def _contains_typefunction(t: Type, seen: set[str] | None = None) -> bool:
    if seen is None:
        seen = set()
    p = get_proper_type(t)
    if isinstance(p, Instance):
        if p.type.fullname == APPLICATION_FULLNAME:
            return True
        if _is_typefunction(p.type) and p.args:
            return True
        return any(_contains_typefunction(a, seen) for a in p.args)
    if isinstance(p, TupleType):
        return any(_contains_typefunction(i, seen) for i in p.items)
    if isinstance(p, UnpackType):
        return _contains_typefunction(p.type, seen)
    if isinstance(p, TypeAliasType):
        alias = p.alias
        if alias is None:
            return False
        if alias.fullname in seen:
            return False
        seen.add(alias.fullname)
        return _contains_typefunction(alias.target, seen)
    return False


def _typefunction_typevar_names(t: Type) -> set[str]:
    """Names of type variables bound to ``TypeFunction`` anywhere in ``t``."""
    p = get_proper_type(t)
    out: set[str] = set()
    if isinstance(p, TypeVarType):
        if _is_typefunction_bound(p.upper_bound):
            out.add(p.name)
    elif isinstance(p, TupleType):
        for item in p.items:
            out |= _typefunction_typevar_names(item)
    elif isinstance(p, UnpackType):
        out |= _typefunction_typevar_names(p.type)
    elif isinstance(p, Instance):
        for arg in p.args:
            out |= _typefunction_typevar_names(arg)
    return out


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------


class _EvalContext(Protocol):
    """The slice of ``AnalyzeTypeContext`` that evaluation actually uses.

    Annotation analysis supplies a real ``AnalyzeTypeContext``; call-site
    refinement supplies a matching stand-in whose ``api`` is the checker's.
    """

    @property
    def type(self) -> Any:  # only ``line``/``column`` of this are read
        ...

    @property
    def context(self) -> Context:
        ...

    @property
    def api(self) -> Any:
        ...


class _Evaluator:
    def __init__(self, ctx: _EvalContext, plugin: TypeFunctionPlugin) -> None:
        self.ctx = ctx
        self.plugin = plugin
        self.fallback = ctx.api.named_type(
            "builtins.tuple", [AnyType(TypeOfAny.special_form)]
        )
        self.steps = 0
        self.degraded = False
        # Module whose namespace unbound template names resolve in.
        self.module: str | None = None
        self.memo: dict[tuple[str, tuple[str, ...]], Type] = {}

    def fail(self, message: str) -> None:
        self.ctx.api.fail(message, self.ctx.context)

    def application(self, fn: Type, args: list[Type]) -> Type:
        info = _lookup(self.plugin, APPLICATION_FULLNAME)
        if not isinstance(info, TypeInfo):
            self.fail(
                f"type function support is not loaded; import {PACKAGE} "
                "in this module to enable it"
            )
            return AnyType(TypeOfAny.from_error)
        return Instance(
            info,
            [fn, TupleType(args, self.fallback)],
            line=self.ctx.type.line,
            column=self.ctx.type.column,
        )

    def eval_typefunction(self, info: TypeInfo, args: list[Type]) -> Type:
        # An argument may itself be an application (``If[IsZero[N], A, B]``), and
        # matching runs on types, so applications are evaluated first. A bare
        # type function class is *not* an application: ``Foreach[ToList, ...]``
        # passes ``ToList`` itself.
        args = [self.eval_argument(a) for a in args]
        args = _flatten_args(args)
        if any(_is_open(a) for a in args):
            return self.application(_class_type(info), args)
        key = (info.fullname, tuple(str(a) for a in args))
        cached = self.memo.get(key)
        if cached is not None:
            return cached
        self.steps += 1
        if self.steps > MAX_APPLICATION_STEPS:
            self.fail(
                f"type function {info.name} exceeded {MAX_APPLICATION_STEPS} "
                "application steps"
            )
            return AnyType(TypeOfAny.from_error)
        if not _signatures_ready(info):
            self.fail(
                f"cannot evaluate {info.name}[...]: __class_getitem__ signatures are "
                "not analyzed yet (prototype limitation: define type functions in an "
                "imported module)"
            )
            return AnyType(TypeOfAny.from_error)
        for fn in _typeform_overloads(info):
            slots = _pattern_slots(fn)
            if slots is None:
                continue
            binding = _Binding()
            if not _match(slots, args, binding):
                continue
            template = self.plugin.template_for(info, fn)
            if template is not None:
                enclosing = self.module
                self.module = info.module_name
                try:
                    result = _TemplateEvaluator(self, binding).eval_template(template)
                finally:
                    self.module = enclosing
            else:
                ret = _ret_type_of(fn)
                if ret is None:
                    continue
                result = self.eval_payload(ret.accept(_Substitution(binding, self.fallback)))
            _log(f"  match {info.name}: {args} -> {result}")
            self.memo[key] = result
            return result
        self.fail(
            f"no __class_getitem__ overload of {info.name} matches "
            f"[{', '.join(str(a) for a in args)}]"
        )
        return AnyType(TypeOfAny.from_error)

    def eval_payload(self, t: Type) -> Type:
        p = get_proper_type(t)
        if isinstance(p, TypeType) and p.is_type_form:
            return self.eval_payload(p.item)
        if isinstance(p, TypeAliasType):
            target = p.alias.target if p.alias is not None else p
            binding = _bind_alias_vars(p.alias, _flatten_args(list(p.args)))
            substituted = target.accept(_Substitution(binding, self.fallback))
            return self.eval_payload(substituted)
        if isinstance(p, TupleType):
            items: list[Type] = []
            for item in p.items:
                items.extend(self.eval_tuple_item(item))
            return TupleType(items, self.fallback)
        if isinstance(p, UnionType):
            return UnionType.make_union([self.eval_payload(i) for i in p.items])
        if isinstance(p, Instance):
            if p.type.fullname == APPLICATION_FULLNAME:
                return self.eval_application(p)
            if _is_typefunction(p.type):
                return self.eval_typefunction(p.type, list(p.args))
            return Instance(p.type, [self.eval_payload(a) for a in p.args])
        if isinstance(p, UnpackType):
            return self.eval_payload(p.type)
        return p

    def eval_argument(self, t: Type) -> Type:
        """Evaluate an argument that is itself an application."""
        p = get_proper_type(t)
        if isinstance(p, Instance) and p.type.fullname == APPLICATION_FULLNAME:
            return self.eval_application(p)
        return t

    def eval_application(self, inst: Instance) -> Type:
        if len(inst.args) != 2:
            self.fail("malformed type function application")
            return AnyType(TypeOfAny.from_error)
        fn, packed = inst.args
        p = get_proper_type(packed)
        args = list(p.items) if isinstance(p, TupleType) else [packed]
        return self.apply(fn, args)

    def apply(self, fn: Type, args: list[Type]) -> Type:
        fn_type = get_proper_type(fn)
        if isinstance(fn_type, Instance) and _is_typefunction(fn_type.type):
            return self.eval_typefunction(fn_type.type, args)
        if isinstance(fn_type, AnyType):
            return AnyType(TypeOfAny.from_error)
        self.fail("the callee of a type function application must be a type function")
        return AnyType(TypeOfAny.from_error)

    def eval_tuple_item(self, item: Type) -> list[Type]:
        p = get_proper_type(item)
        if isinstance(p, UnpackType):
            inner = get_proper_type(p.type)
            if isinstance(inner, TupleType):
                out: list[Type] = []
                for inner_item in inner.items:
                    out.extend(self.eval_tuple_item(inner_item))
                return out
            if isinstance(inner, Instance) and inner.type.fullname == APPLICATION_FULLNAME:
                return self.splice(self.eval_application(inner))
            if isinstance(inner, Instance) and _is_typefunction(inner.type):
                return self.splice(self.eval_typefunction(inner.type, list(inner.args)))
            if isinstance(inner, TypeAliasType):
                return self.splice(self.eval_payload(inner))
            self.fail("a tuple template can only unpack tuple types or applications")
            return [AnyType(TypeOfAny.from_error)]
        return [self.eval_payload(p)]

    def splice(self, value: Type) -> list[Type]:
        p = get_proper_type(value)
        if isinstance(p, TupleType):
            out: list[Type] = []
            for item in p.items:
                out.extend(self.eval_tuple_item(item))
            return out
        self.fail("the unpacked value must evaluate to a tuple type")
        return [AnyType(TypeOfAny.from_error)]


def _unanalyzed_template(fn: FuncDef) -> Type | None:
    ut = getattr(fn, "unanalyzed_type", None)
    if isinstance(ut, CallableType):
        return ut.ret_type
    return None


class _TemplateEvaluator:
    """Evaluates a result template taken from the *unanalyzed* annotation.

    A template is a syntactic object: ``Func[First]`` applies whatever ``Func``
    is bound to, and ``*Foreach[...]`` splices the tuple produced by an
    application. Evaluating the unanalyzed form keeps this independent of how
    the checker analyzes annotations that are only meaningful as templates.
    """

    def __init__(self, base: _Evaluator, binding: _Binding) -> None:
        self.base = base
        self.binding = binding

    def eval_template(self, t: Type) -> Type:
        if isinstance(t, UnboundType):
            name = t.name.split(".")[-1]
            if name == "TypeForm" and len(t.args) == 1:
                return self.eval_template(t.args[0])
            if name == "tuple":
                # ``tuple[()]`` and a bare ``tuple`` both mean the empty tuple
                # inside a template; ``tuple`` is never a template argument.
                return TupleType(self.eval_tuple_args(t.args), self.base.fallback)
            bound = self.binding.types_by_name.get(name)
            if bound is not None:
                if not t.args:
                    return bound
                return self.base.apply(bound, self.eval_args(t.args))
            if name in ("Never", "NoReturn"):
                # Special forms rather than names, so there is nothing to look up.
                return UninhabitedType()
            if name == "Literal" and t.args:
                literal = self.literal_type(t)
                if literal is not None:
                    return literal
            info = self.resolve_info(t.name)
            if info is not None and _is_typefunction(info) and t.args:
                return self.base.eval_typefunction(info, self.eval_args(t.args))
            return self.analyze(t)
        if isinstance(t, TupleType):
            return TupleType(self.eval_tuple_args(list(t.items)), self.base.fallback)
        if isinstance(t, UnionType):
            return UnionType.make_union([self.eval_template(i) for i in t.items])
        return self.base.eval_payload(t)

    def eval_args(self, args: Sequence[Type]) -> list[Type]:
        out: list[Type] = []
        for arg in args:
            if isinstance(arg, UnpackType) and isinstance(arg.type, UnboundType):
                name = arg.type.name.split(".")[-1]
                if not arg.type.args and name in self.binding.tuples_by_name:
                    out.extend(self.binding.tuples_by_name[name])
                    continue
            out.extend(self.eval_tuple_arg(arg))
        return out

    def eval_tuple_args(self, args: Sequence[Type]) -> list[Type]:
        out: list[Type] = []
        for arg in args:
            out.extend(self.eval_tuple_arg(arg))
        return out

    def eval_tuple_arg(self, arg: Type) -> list[Type]:
        if isinstance(arg, UnpackType):
            inner = arg.type
            if isinstance(inner, UnboundType):
                name = inner.name.split(".")[-1]
                if not inner.args and name in self.binding.tuples_by_name:
                    return list(self.binding.tuples_by_name[name])
            return self.base.splice(self.eval_template(inner))
        return [self.eval_template(arg)]

    def analyze(self, t: UnboundType) -> Type:
        """Analyze a template leaf with the ordinary type analyzer."""
        info = self.resolve_info(t.name)
        if info is not None and len(info.defn.type_vars) == len(t.args):
            return Instance(info, self.eval_args(t.args))
        sentinel_type = self.resolve_sentinel(t)
        if sentinel_type is not None:
            return sentinel_type
        analyze = getattr(self.base.ctx.api, "analyze_type", None)
        if analyze is None:
            # The checker exposes no type analyzer; let the caller discard the
            # result rather than guess what the leaf meant.
            self.base.degraded = True
            _degrade(f"no analyzer for '{t.name}'")
            return t
        if t.args:
            bare = UnboundType(t.name, [], line=t.line, column=t.column)
            resolved = cast(Type, get_proper_type(analyze(bare)))
            if isinstance(resolved, Instance) and len(resolved.args) == len(t.args):
                return Instance(resolved.type, self.eval_args(t.args))
        return analyze(t)

    def literal_type(self, t: UnboundType) -> Type | None:
        """Evaluate ``Literal[True]``-shaped templates to literal types."""
        items: list[Type] = []
        for arg in t.args:
            if not isinstance(arg, RawExpressionType):
                return None
            value = arg.literal_value
            if value is None:
                return None
            info = self.resolve_info(arg.base_type_name.rsplit(".", 1)[-1])
            if info is None:
                return None
            items.append(
                LiteralType(
                    value=value,
                    fallback=Instance(info, []),
                    line=t.line,
                    column=t.column,
                )
            )
        return items[0] if len(items) == 1 else UnionType.make_union(items)

    def resolve_sentinel(self, t: UnboundType) -> Type | None:
        """Resolve a PEP 661 sentinel name to its singleton literal type."""
        if t.args:
            return None
        for fullname in self._candidates(t.name):
            node = _lookup(self.base.plugin, fullname)
            if isinstance(node, Var) and node.is_sentinel:
                bound = get_proper_type(node.type)
                if isinstance(bound, LiteralType):
                    return LiteralType(
                        value=bound.value,
                        fallback=bound.fallback,
                        line=t.line,
                        column=t.column,
                    )
        return None

    def _candidates(self, name: str) -> list[str]:
        candidates = [name]
        if self.base.module:
            candidates.append(f"{self.base.module}.{name}")
        for module in ("builtins", "typing", "types"):
            candidates.append(f"{module}.{name}")
        return candidates

    def resolve_info(self, name: str) -> TypeInfo | None:
        """Resolve a template name to a class, independent of the caller's scope.

        ``lookup_qualified`` resolves in the module being checked, which is the
        caller at a call site, so it is only a last resort: a template such as
        ``Fold[...]`` must keep naming the module that defined it.
        """
        for fullname in self._candidates(name):
            node = _lookup(self.base.plugin, fullname)
            if isinstance(node, TypeInfo):
                return node
        lookup = getattr(self.base.ctx.api, "lookup_qualified", None)
        if lookup is None:
            return None
        try:
            sym = lookup(name, self.base.ctx.type, suppress_errors=True)
        except Exception:  # noqa: BLE001 - mypy internals raise arbitrary errors
            return None
        node = getattr(sym, "node", None)
        return node if isinstance(node, TypeInfo) else None


def _mentions_application(t: Type, seen: set[int] | None = None) -> bool:
    """Whether ``t`` still contains an unevaluated application node."""
    p = get_proper_type(t)
    if isinstance(p, Instance):
        if p.type.fullname == APPLICATION_FULLNAME:
            return True
        return any(_mentions_application(a, seen) for a in p.args)
    if isinstance(p, TupleType):
        return any(_mentions_application(i, seen) for i in p.items)
    if isinstance(p, UnionType):
        return any(_mentions_application(i, seen) for i in p.items)
    if isinstance(p, UnpackType):
        return _mentions_application(p.type, seen)
    if isinstance(p, TypeType):
        return _mentions_application(p.item, seen)
    alias = p if isinstance(p, TypeAliasType) else None
    if alias is not None and alias.alias is not None:
        seen = set() if seen is None else seen
        if id(alias.alias) in seen:
            return False
        seen.add(id(alias.alias))
        return _mentions_application(alias.alias.target, seen)
    return False


class _CallSiteApi:
    """Analyzer-shaped facade over the checker's plugin interface.

    Refinement happens after the checker already reported everything it wanted
    to report, so diagnostics are dropped instead of duplicated.
    """

    def __init__(self, raw: Any, plugin: TypeFunctionPlugin) -> None:
        self.raw = raw
        self.plugin = plugin

    def named_type(self, fullname: str, args: list[Type] | None = None) -> Instance:
        info = _lookup(self.plugin, fullname)
        if isinstance(info, TypeInfo):
            return Instance(info, list(args or []))
        return self.raw.named_type(fullname, args or [])

    def fail(self, msg: str, ctx: Context, *, code: Any = None) -> None:
        _log("call-site evaluation:", msg)

    def lookup_qualified(
        self, name: str, ctx: Context, *, suppress_errors: bool = False
    ) -> Any:
        return self.raw.lookup_qualified(name, ctx, suppress_errors=suppress_errors)


class _CallSiteContext:
    """Stand-in for ``AnalyzeTypeContext`` at a call site."""

    type: Type
    context: Context
    api: _CallSiteApi

    def __init__(self, declared: Type, context: Context, api: _CallSiteApi) -> None:
        self.type = declared
        self.context = context
        self.api = api


def _erase_literal_values(t: Type) -> Type:
    """Drop ``Literal[1]?`` style last-known values from a refined type.

    Inference keeps last-known values on expression types; a refined call-site
    type is a declared type, where mypy widens them to plain instances.
    """
    p = get_proper_type(t)
    if isinstance(p, Instance):
        if p.last_known_value is None and not p.args:
            return p
        # ``copy_modified`` is typed with mypy's unexported ``Bogus`` sentinel.
        return p.copy_modified(  # pyright: ignore[reportUnknownMemberType]
            args=[_erase_literal_values(a) for a in p.args], last_known_value=None
        )
    if isinstance(p, TupleType):
        return p.copy_modified(items=[_erase_literal_values(i) for i in p.items])
    if isinstance(p, UnionType):
        return UnionType.make_union([_erase_literal_values(i) for i in p.items])
    if isinstance(p, UnpackType):
        return UnpackType(_erase_literal_values(p.type))
    return p


def _refine_call(plugin: TypeFunctionPlugin, ctx: FunctionContext | MethodContext) -> Type:
    """Evaluate an application that inference has just made concrete.

    A generic function returning ``Alias[*Ts]`` keeps the application opaque
    after substitution, because substitution itself is not observable by a
    plugin. The call-site hook runs afterwards, sees the substituted node in
    ``default_return_type``, and can evaluate it.
    """
    declared = ctx.default_return_type
    if not _mentions_application(declared):
        return declared
    evaluator = _Evaluator(
        _CallSiteContext(declared, ctx.context, _CallSiteApi(ctx.api, plugin)), plugin
    )
    try:
        refined = evaluator.eval_payload(declared)
    except Exception:  # noqa: BLE001 - a refinement must never break a run
        _log("call-site evaluation raised for", declared)
        return declared
    if evaluator.degraded or _mentions_application(refined):
        _degrade("call-site evaluation gave up")
        _log(f"call-site not refined: {declared} -> {refined} degraded={evaluator.degraded}")
        return declared
    if isinstance(get_proper_type(refined), AnyType):
        return declared
    refined = _erase_literal_values(refined)
    _log(f"call-site evaluation: {declared} -> {refined}")
    return refined


def _lookup(plugin: Plugin, fullname: str) -> object | None:
    try:
        sym = plugin.lookup_fully_qualified(fullname)
    except (KeyError, AssertionError):
        return None
    return sym.node if sym is not None else None


def _scoped_type_var(ctx: AnalyzeTypeContext, fullname: str, name: str) -> TypeVarType | None:
    scope: Any = getattr(ctx.api, "tvar_scope", None)
    while scope is not None:
        table: dict[str, Any] = getattr(scope, "scope", None) or {}
        found: Any = table.get(fullname)
        if isinstance(found, TypeVarType):
            return found
        for value in table.values():
            if isinstance(value, TypeVarType) and value.name == name:
                return value
        scope = getattr(scope, "parent", None)
    return None


def _typevar_type_of(expr: TypeVarExpr) -> TypeVarType:
    return TypeVarType(
        expr.name,
        expr.fullname,
        TypeVarId(0),
        expr.values,
        expr.upper_bound,
        expr.default,
        expr.variance,
    )


# ---------------------------------------------------------------------------
# type analysis hooks
# ---------------------------------------------------------------------------


def _hook_typefunction_class(
    ctx: AnalyzeTypeContext, plugin: TypeFunctionPlugin, info: TypeInfo
) -> Type:
    if not ctx.type.args:
        return _class_type(info)
    if info.defn.type_vars:
        ctx.api.fail(
            f"type function class {info.name} must not declare class-level type "
            "parameters; remove the class type variables",
            ctx.context,
        )
        return AnyType(TypeOfAny.from_error)
    analyzed = [_analyze_arg(ctx, arg) for arg in ctx.type.args]
    return _Evaluator(ctx, plugin).eval_typefunction(info, analyzed)


def _hook_alias(ctx: AnalyzeTypeContext, plugin: TypeFunctionPlugin, alias: TypeAlias) -> Type:
    if not ctx.type.args:
        return TypeAliasType(alias, [], line=ctx.type.line, column=ctx.type.column)
    args = _flatten_args([_analyze_arg(ctx, arg) for arg in ctx.type.args])
    if any(_is_open(a) for a in args):
        return TypeAliasType(alias, args, line=ctx.type.line, column=ctx.type.column)
    evaluator = _Evaluator(ctx, plugin)
    binding = _bind_alias_vars(alias, args)
    target = alias.target.accept(_Substitution(binding, evaluator.fallback))
    return evaluator.eval_payload(target)


def _hook_typeform_tuple(ctx: AnalyzeTypeContext, info: TypeInfo) -> Type:
    if not ctx.type.args:
        return Instance(info, [])
    args = _flatten_args([_analyze_arg(ctx, arg) for arg in ctx.type.args])
    if any(_is_open(a) for a in args):
        return Instance(info, args)
    return TupleType(
        [TypeType.make_normalized(a, is_type_form=True) for a in args],
        ctx.api.named_type("builtins.tuple", [AnyType(TypeOfAny.special_form)]),
    )


def _hook_type_var_application(
    ctx: AnalyzeTypeContext, plugin: TypeFunctionPlugin, tv: TypeVarType
) -> Type:
    if not ctx.type.args:
        return tv
    args = [_analyze_arg(ctx, arg) for arg in ctx.type.args]
    return _Evaluator(ctx, plugin).application(tv, args)


def _hook_scoped_type_var_application(
    ctx: AnalyzeTypeContext, plugin: TypeFunctionPlugin, fullname: str
) -> Type:
    name = fullname.rsplit(".", 1)[-1]
    tv = _scoped_type_var(ctx, fullname, name)
    if tv is None:
        if ctx.type.args:
            ctx.api.fail(f'Type variable "{name}" used with arguments', ctx.context)
        return AnyType(TypeOfAny.special_form)
    if not ctx.type.args:
        return tv
    if not _is_typefunction_bound(tv.upper_bound):
        ctx.api.fail(f'Type variable "{name}" used with arguments', ctx.context)
        return AnyType(TypeOfAny.special_form)
    args = [_analyze_arg(ctx, arg) for arg in ctx.type.args]
    return _Evaluator(ctx, plugin).application(tv, args)


class TypeFunctionPlugin(Plugin):
    """Entry point: ``plugins = declarativetypefunctions.plugin``."""

    def __init__(self, options: Options) -> None:
        super().__init__(options)
        if DEBUG:
            atexit.register(_report_degraded)
        self._applied_names: set[str] | None = None
        self._applied_names_size = -1
        self._template_cache: dict[tuple[str, str, int, int], Type | None] = {}

    def template_for(self, info: TypeInfo, fn: FuncDef) -> Type | None:
        """The result template of one type function overload.

        The template must stay *syntactic* (``Func[A]`` and ``*App[...]`` are
        only meaningful as templates), so the source annotation is preferred;
        ``unanalyzed_type`` may be missing or already processed after a cache
        load.
        """
        template = self._template_from_source(info, fn)
        if template is not None:
            return template
        return _unanalyzed_template(fn)

    def _template_from_source(self, info: TypeInfo, fn: FuncDef) -> Type | None:
        modules = self._modules or {}
        module = modules.get(info.module_name)
        if module is None:
            return None
        overloads = _typeform_overloads(info)
        try:
            index = overloads.index(fn)
        except ValueError:
            return None
        path = module.path
        try:
            mtime = Path(path).stat().st_mtime_ns
        except OSError:
            return None
        key = (path, info.fullname, index, mtime)
        cached = self._template_cache.get(key, _MISSING)
        if cached is not _MISSING:
            return cached
        template: Type | None = None
        try:
            source = Path(path).read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (OSError, SyntaxError, UnicodeDecodeError):
            self._template_cache[key] = None
            return None
        cls = _find_class(tree, info.fullname, info.module_name)
        if cls is not None:
            defs = [
                stmt
                for stmt in cls.body
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
                and stmt.name == "__class_getitem__"
            ]
            if index < len(defs):
                returns = defs[index].returns
                if returns is not None:
                    segment = ast.get_source_segment(source, returns)
                    if segment:
                        try:
                            _, template = parse_type_comment(
                                f"({segment})", line=1, column=0, errors=None
                            )
                        except Exception:  # noqa: BLE001 - malformed annotations
                            template = None
        self._template_cache[key] = template
        return template

    def report_config_data(self, ctx: ReportConfigContext) -> object:
        # Cache key: bump when evaluation semantics change.
        return {"declarative-type-functions": 3}

    def _applied_type_var_names(self) -> set[str]:
        modules = self._modules or {}
        size = len(modules)
        if self._applied_names is not None and size == self._applied_names_size:
            return self._applied_names
        names: set[str] = set()
        for module in modules.values():
            for sym in module.names.values():
                node = sym.node
                if not isinstance(node, TypeInfo):
                    continue
                for fn in _typeform_overloads(node):
                    for slot in _pattern_slots(fn) or []:
                        names |= _typefunction_typevar_names(slot)
        self._applied_names = names
        self._applied_names_size = size
        return names

    def get_customize_class_mro_hook(
        self, fullname: str
    ) -> Callable[[ClassDefContext], None] | None:
        # Definition-site check: a type function class must not be generic.
        if self._modules is None:
            return None
        sym = self.lookup_fully_qualified(fullname)
        node = sym.node if sym is not None else None
        if not isinstance(node, TypeInfo) or not node.defn.type_vars:
            return None
        if not _defines_typeform_hook(node):
            return None
        name = node.name

        def hook(ctx: ClassDefContext) -> None:
            ctx.api.fail(
                f"type function class {name} must not declare class-level type "
                "parameters; remove the class type variables",
                ctx.cls,
            )

        return hook

    def get_type_analyze_hook(
        self, fullname: str
    ) -> Callable[[AnalyzeTypeContext], Type] | None:
        if self._modules is None:
            return None
        sym = self.lookup_fully_qualified(fullname)
        node = sym.node if sym is not None else None

        if isinstance(node, TypeVarExpr) and _is_typefunction_bound(node.upper_bound):
            tv = _typevar_type_of(node)
            return lambda ctx: _hook_type_var_application(ctx, self, tv)

        if fullname.rsplit(".", 1)[-1] in self._applied_type_var_names():
            return lambda ctx: _hook_scoped_type_var_application(ctx, self, fullname)

        if isinstance(node, TypeAlias) and _contains_typefunction(node.target):
            return lambda ctx: _hook_alias(ctx, self, node)

        if isinstance(node, TypeInfo) and node.fullname == TYPEFORM_TUPLE_FULLNAME:
            return lambda ctx: _hook_typeform_tuple(ctx, node)

        if isinstance(node, TypeInfo) and _is_typefunction(node):
            return lambda ctx: _hook_typefunction_class(ctx, self, node)

        return None

    def get_function_hook(
        self, fullname: str
    ) -> Callable[[FunctionContext], Type] | None:
        # Runs after inference, which is the only moment a plugin can observe an
        # application that substitution has just made concrete.
        return self._refine_call_hook

    def get_method_hook(self, fullname: str) -> Callable[[MethodContext], Type] | None:
        return self._refine_call_hook

    def _refine_call_hook(self, ctx: FunctionContext | MethodContext) -> Type:
        return _refine_call(self, ctx)


def plugin(version: str) -> type[Plugin]:
    return TypeFunctionPlugin
