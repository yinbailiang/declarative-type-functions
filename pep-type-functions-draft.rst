PEP: 9999
Title: Type Functions via TypeForm-Returning __class_getitem__
Author: yinbailiang <yinbailiang@foxmail.com>
Sponsor: TODO (a core developer willing to sponsor this PEP)
Discussions-To: TODO (thread on discuss.python.org)
Status: Draft
Type: Standards Track
Requires: 747
Created: 13-Dec-2026
Python-Version: 3.16
Post-History: TODO
Content-Type: text/x-rst

.. note::

    Draft — not submitted. This Markdown file is the working copy; ``pep-type-functions-draft.rst`` is generated from it by ``tools/md2rst.py`` and is the file that would be submitted to the ``python/peps`` repository.



Abstract
--------

This PEP defines the static meaning of subscripting a class in a type expression
(``A[X1, ..., Xn]``), provided the selected ``__class_getitem__`` overload is
annotated to return ``TypeForm[R]``. For such classes — called **type function
classes** — the subscription denotes ``R`` after substituting the declared
pattern bindings. This lets libraries define type-level functions, including
variadic maps over tuples, without introducing higher-kinded types and without
executing user code at type-check time.

The feature is declarative: a type checker matches the declared overload
patterns and substitutes type arguments; it never calls the runtime
implementation. Evaluation in this version is **ground**: it is performed only
when every type argument is concrete. Applications with open type variables
stay opaque (or produce a diagnostic); symbolic evaluation is explicitly out of
scope for this PEP.


Motivation
----------

Python's type system already contains several checker-defined special forms,
such as ``Annotated``, ``Literal``, ``ClassVar``, ``Required`` and ``ReadOnly``. Libraries
cannot define new ones. When a library needs a type-level transformation, it
must either rely on a checker plugin (which does not work across checkers) or
generate large, combinatorial stubs.

At runtime, ``A[X]`` already means ``A.__class_getitem__(X)`` (PEP 560), and
libraries use this hook extensively (pydantic, SQLAlchemy, attrs, cattrs, and
others). PEP 747 (``TypeForm``) is Final and available since Python 3.15; it
provides a way to describe the type of a type expression, which makes it
possible to write the *signature* of a type-level function:

.. code-block:: python

    @classmethod
    def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[list[T]]: ...

The missing piece is the rule that turns a subscription of such a class into
the result described by its ``TypeForm`` in a static context. This PEP supplies
that rule.

There is no existing machinery to reuse at this layer: ``TypeForm`` only
describes the case where a value already *is* a type form, and "apply a type
function to an argument" does not exist in current checkers. For example, mypy
rejects ``ToList[int]`` (``The type "type[ToList]" is not generic and not indexable``), so ``e: TypeForm[list[int]] = ToList[int]`` cannot be written. The
rule must be defined in checker cores, not merely described by annotations.

The feature is **gradual**: a checker that does not implement this PEP needs to
do nothing — it treats ``C[X1, ..., Xn]`` as an ordinary ``__class_getitem__`` call
and yields the unspecialized class ``C`` (measured on Pyright 1.1.414:
``Foreach[ToList, int, str]`` evaluates to ``Foreach`` and ``ListBox[int]`` to
``ListBox``, with no diagnostic). Code therefore still passes on older checkers;
only the type-level transformation does not happen. This degradation is
acceptable precisely because a type function class must not be generic (see
"Terms"): the erased ``C`` is a stable, non-parameterized type that cannot be
confused with class specialization. Erasing to ``C`` rather than to ``Any`` is
deliberate: **code that does not depend on the transformation result keeps
passing; code that does depend on it gets a type mismatch at the use site
instead of silently receiving a wrong type**.

A representative use case is a variadic map over a tuple of types:

.. code-block:: python

    class TypeFunction(Protocol):
        @classmethod
        def __class_getitem__(cls, args: Any) -> TypeForm[Any]: ...


    class ToList:

        @classmethod
        def __class_getitem__[Type](cls, args: TypeForm[Type]) -> TypeForm[list[Type]]

    class Foreach:
        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction, First, *Rest](
            cls, args: TypeFormTuple[Func, First, *Rest]
        ) -> TypeForm[tuple[Func[First], *Foreach[Func, *Rest]]]: ...

        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction](
            cls, args: TypeForm[Func]
        ) -> TypeForm[tuple[()]]: ...

        @classmethod
        def __class_getitem__(cls, args: Any) -> Any:
            args: tuple[Any, ...] = (
                args if isinstance(args, tuple) else (args,)
            )
            func, *types = args
            if not types:
                return tuple[()]
            forms = tuple(func[t] for t in types)
            return tuple[forms]


    type Lists[*Ts] = Foreach[ToList, *Ts]
    # Lists[int, str]
    # -> Foreach[ToList, int, str]
    # -> tuple[ToList[int], *Foreach[ToList, str]]
    # -> tuple[ToList[int], *tuple[ToList[str], *Foreach[ToList]]]
    # -> tuple[ToList[int], *tuple[ToList[str], *tuple[()]]]
    # -> tuple[ToList[int], ToList[str], *tuple[()]]
    # -> tuple[ToList[int], ToList[str]]
    # -> tuple[list[int], list[str]]

This cannot be expressed with ``TypeVarTuple`` alone: PEP 646 can unpack a tuple
type, but it cannot apply a type constructor to each element. It also cannot be
expressed with an ordinary generic alias, because Python has no type-level
lambda. A small, declarative rule is enough to cover this class of
transformations.


Rationale
---------


Reusing existing mechanisms
~~~~~~~~~~~~~~~~~~~~~~~~~~~

This proposal adds no new syntax and changes no runtime behavior. It reuses:

* ``__class_getitem__`` and subscription (PEP 560);

* type parameter syntax and lazy aliases (PEP 695);

* ``TypeVarTuple`` and ``Unpack`` (PEP 646);

* ``TypeForm`` (PEP 747).

The only new normative content is the evaluation rule plus a small vocabulary
for type-level application and tuple splicing.

``TypeFormTuple`` is not a new mechanism but a sibling of ``TypeForm`` at the same
layer: at runtime ``C[X]`` receives ``X``, not ``(X,)``, so "a single type form" and
"an argument list of type forms" need two spellings. Putting the latter in
``typing`` (rather than in a library marker or an ordinary ``Protocol``) keeps the
two spellings in one place and recognizable by name, so checkers do not have to
special-case a third-party module.


Ground, closed evaluation
~~~~~~~~~~~~~~~~~~~~~~~~~

Evaluation happens only when all arguments are concrete. This makes the feature
deterministic and cacheable, and implementable across checkers. It also bounds
the blast radius: libraries can define finite type transformations, but cannot
encode arbitrary symbolic type-level programs. Open applications are a
non-goal.


Marker-based semantics have precedent
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

PEP 681 showed that a library can declare checker semantics with a marker plus a
prescribed signature shape. This PEP follows the same model: the return
annotation ``TypeForm[R]`` is the marker that opts a class into type function
semantics.


Specification
-------------


Terms
~~~~~

**Type function class**: a class with one or more ``__class_getitem__`` overloads
whose return annotations have the form ``TypeForm[R]``. A type function class
**must not declare class-level type parameters** (that is, it must not be
generic): class parameters mean specialization, while the ``args`` pattern
parameters mean type function application; these are incompatible mechanisms,
and when both are present the static meaning of ``C[X]`` diverges across checkers
(see the gradual degradation in "Motivation"). A checker should report an
error when it sees a class that returns ``TypeForm[...]`` and also declares class
parameters.

**Type function overload**: one such overload. Its ``args`` parameter is a
*pattern* over the subscription arguments:

* ``TypeForm[T]`` matches one subscription argument. ``T`` may be a type variable,
  a concrete type, or a nested structural pattern such as
  ``tuple[T, *Rest]`` or ``Box[T, *Rest]``; a type variable binds to the entity
  that the argument denotes.

* ``TypeFormTuple[T1, ..., Tn]`` matches the **argument list**. At most one
  ``*Ts`` may appear, in any position. Fixed slots before and after it match
  positionally; ``*Ts`` captures the zero or more arguments between them. The
  slots are themselves patterns: a slot may name a generic class
  (``Box[T, *Ts]``), a tuple (``tuple[T, *Ts]``), or a ``Callable``; matching recurses
  into the nested structure. ``TypeFormTuple`` is the static spelling of "an
  argument list made of type forms"; element-wise it means
  ``tuple[TypeForm[T1], ..., TypeForm[Tn]]``.

A subscription can never have zero arguments: ``C[]`` is a syntax error, and
``C[()]`` is "one empty tuple argument". Hence ``TypeFormTuple[*Ts]`` containing
only the variadic slot matches no subscription that can be written in source
when the capture is empty; it can only occur as an intermediate state of
substitution, and this PEP gives it no meaning. When fixed slots surround
``*Ts``, an empty capture is allowed: ``TypeFormTuple[T, *Ts, U]`` matches
``(A, B)`` with ``T = A``, ``U = B``, and ``Ts`` empty.

Static counting follows the **syntactic argument list**, not the runtime shape:
``C[X, Y]`` passes the tuple ``(X, Y)`` and ``C[X]`` passes ``X``, but ``C[X,]`` is one
argument statically while the runtime receives ``(X,)``. Library implementations
should normalize the runtime shape according to PEP 560.

``TypeFormTuple`` is a special form that this PEP adds to ``typing``, a sibling of
``TypeForm``: the latter describes one type form, the former describes an
argument list of type forms. It is deliberately not a library marker or an
ordinary ``Protocol``, because the two concepts are adjacent; splitting them
across modules would fragment the semantics and force checkers to special-case
a third-party module name. Older Python versions get it from
``typing_extensions`` first. With concrete arguments it is equivalent to the
corresponding tuple of ``TypeForm``s; with open arguments it stays opaque and
serves as a pattern. Its runtime value is an ordinary tuple of type objects;
the spelling is a static device. In ``args``, there are exactly two pattern
spellings: ``TypeForm[T]`` and ``TypeFormTuple[...]``.


Evaluation in a type position
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

When a type checker analyzes the type expression ``C[A1, ..., An]`` and the symbol
``C`` resolves to a type function class, it does not treat the expression as an
instance of ``C``; it performs these steps:

1. Select the first type function overload whose ``args`` pattern matches the
   argument tuple ``(A1, ..., An)`` using the structural matching relation below.
   Matching binds type variables and type variable tuples. V1 uses ordered,
   first-match dispatch; subtype-based dispatch is not part of the matching
   relation. Binding assigns a type variable to the entity denoted by the
   argument: the argument ``ToList`` of ``args: TypeForm[Func]`` binds ``Func`` to the
   type ``ToList`` (which is why the annotation is valid: ``type[ToList]`` is a
   subtype of ``TypeForm[ToList]``); each slot of ``TypeFormTuple[...]`` binds the
   same way.

2. Substitute the bindings into the overload's return type.

3. Evaluate the payload ``R`` of the resulting ``TypeForm[R]``:

   * type function applications (``F[A]``) are evaluated per "Type function
     application";

   * unpacking items ``*T`` in a ``tuple[...]`` template are flattened per
     "Unpacking in a tuple template";

   * type function applications nested in ``R`` are evaluated recursively;

   * ``TypeForm[R]`` values are unwrapped.

4. The result of the original type expression is the evaluated ``R``.

Evaluation happens only when the selected overload and all arguments are
concrete. If any argument is an open ``TypeVar`` or ``TypeVarTuple``, the expression
stays an unevaluated application (an opaque type), and using it where a concrete
type is required may produce a diagnostic.


Structural matching
~~~~~~~~~~~~~~~~~~~

Matching is a deterministic, recursive relation between a pattern and an actual
type. It binds pattern variables and never distributes over unions.

**Type variables.** A pattern ``T`` binds ``T`` to the actual type. If ``T`` occurs
again in the same overload, as in ``TypeFormTuple[T, T]``, the second occurrence
must be structurally identical to the first. Alias targets are normalized before
comparison, and a bound or constrained type parameter must accept the actual
type. This repeated-variable rule is itself the primitive needed for type
equality and does not require a special equality type function.

**Sequences.** Argument lists, tuple elements, generic type arguments, and
Callable parameters use one sequence rule. At most one variadic item (a ``*Ts`` or
an unpacked ``TypeVarTuple``) may appear. Fixed items before and after it match
positionally; the variadic item binds to the tuple of captured items. Multiple
variadic items are rejected. A single variadic item with no fixed items may not
capture zero arguments at the top-level ``TypeFormTuple`` (see "Terms"), while
nested tuple, generic, and Callable positions allow an empty capture. Captured
tuple elements must be finite: an unbounded element such as the element type of
``tuple[int, ...]`` cannot be captured. Captured Callable parameters must be
simple positional parameters.

**Generic classes.** A pattern class matches only the same generic class, not a
subclass or an unrelated class with the same shape. Its type arguments are
matched recursively with the sequence rule. An unparameterized pattern class
matches any specialization. A tuple pattern additionally distinguishes fixed
elements from an unbounded element.

**Callables.** ``Callable[P, R]`` binds ``P`` to the actual parameter list, then
matches ``R``. A concrete pattern matches parameter categories and types
positionally; a variadic ``TypeVarTuple`` captures the remaining simple positional
parameters. ``Callable[..., R]`` ignores the parameter list and matches ``R``.

**Literals and unions.** Literal values must be identical: ``Literal[0]`` does not
match ``Literal[False]`` or ``int``. A union pattern or actual type matches only when
the two unions are structurally identical; V1 does not distribute variables
across union members. ``Any`` and ``Unknown`` actual values match concrete patterns
without introducing a binding, while a type-variable pattern binds them like any
other actual type.

Open type variables and type-variable tuples may be bound during matching; they
do not make a pattern fail. They make the resulting application open, so
evaluation keeps it opaque (see "Evaluation in a type position"). Matching never
guesses a type or performs symbolic substitution.


Type function application
~~~~~~~~~~~~~~~~~~~~~~~~~

A type variable may be applied inside a result template. If ``F`` is a type
function class, or the bound of ``F`` is a type function class (or a protocol
declaring a ``TypeForm``-returning ``__class_getitem__``), then ``F[A]`` denotes
applying the type function represented by ``F`` (or its current binding) to ``A``;
``F[A, B]`` is equivalent to an application with ``(A, B)`` as the argument list.
Substitution precedes evaluation, so the template ``Func[First]`` of ``Foreach``
becomes ``ToList[int]`` when ``Func = ToList`` and ``First = int``.

``TypeFunction`` is not a normative name in this PEP: it is a **documentation
convention**. Any object with a ``TypeForm``-returning ``__class_getitem__`` can act
as the bound of a type function, and checkers recognize that structure; the
standard library does not provide this name and does not thereby introduce a
kind for constructors.

Applications may appear only in result templates (the payload ``R`` of
``TypeForm[R]``, including alias targets), never in ordinary type positions. At
evaluation time ``F`` must be bound to a concrete type function class, otherwise
the checker reports an error. This PEP performs no kind inference and does not
support partial application.

The proof-of-concept implementation cannot reliably resolve type parameters in a
class scope, so writing ``F[A]`` in a class scope is a known V1 limitation;
function and alias type parameter scopes are unaffected.


Unpacking in a tuple template
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Inside a result template (the ``R`` of ``TypeForm[R]``), ``tuple[...]`` supports
unpacking items ``*T``. Evaluation flattens the tuple template into a flat tuple
type:

1. Evaluate ``T`` first.

2. If ``T`` evaluates to a tuple type ``tuple[X1, ..., Xm]``, splice ``X1, ..., Xm``
   into the enclosing tuple; if some ``Xi`` is itself an unpacking item, expand it
   recursively.

3. If ``T`` is an unevaluated type function application, evaluate the application
   first and then splice per rule 2. Hence
   ``tuple[ToList[int], *Foreach[ToList, str]]`` is valid: the tuple result of
   ``Foreach`` is computed first and then spliced.

4. The empty tuple ``tuple[()]`` expands to zero elements.

5. The result is always a flat tuple type: ``tuple[A, *tuple[B, C]]`` evaluates to
   ``tuple[A, B, C]``, with no unevaluated ``Unpack`` left behind.

Unpacking follows these rules only in a ``tuple[...]`` that serves as a result
template; in ordinary type positions ``Unpack`` keeps its PEP 646 rules.


Aliases
~~~~~~~

PEP 695 type aliases are lazy. If an alias target contains a type function
application, alias expansion substitutes the alias arguments into the target.
If the substituted application has concrete arguments, the checker evaluates
it; if it is still open, it stays opaque. This permits

.. code-block:: python

    type List[*Ts] = Foreach[ToList, *Ts]

    type IntStr = List[int, str]   # tuple[list[int], list[str]]

without requiring symbolic evaluation inside the alias definition.


Overloads and dispatch
~~~~~~~~~~~~~~~~~~~~~~

Type function overloads are ordered. A checker must not reject these
``__class_getitem__`` overloads merely because they overlap in the ordinary
value-level sense; ordered matching is part of type function semantics. If this
proves too implicit, a later revision may introduce a dedicated decorator or
marker.

If no overload matches, the checker reports an error at the subscription site
and lets the expression evaluate to ``Any``. If evaluation exceeds the
implementation-defined fuel range, behavior is undefined (see "Termination and
conformance").


Definition order
~~~~~~~~~~~~~~~~

Type function definitions are ordinary definitions and carry no ordering or
import requirement: a type function may be used before its definition, in the
same module as its use, and its overloads may refer to the class itself.
Evaluation does need the ``__class_getitem__`` signatures, so a checker that
reaches a use before those signatures are analyzed must defer the enclosing
definition and retry, as it already does for other order-dependent annotations.
It must not fall back to ``Any``.

Putting type functions in a separate, imported module is **recommended but not
required**: their signatures are then always complete when a use site is
analyzed, so no deferral is needed. The prototype in "Reference Implementation"
supports only that arrangement.


Termination and conformance
~~~~~~~~~~~~~~~~~~~~~~~~~~~

The fuel mechanism is implementation-defined but must satisfy these constraints:

* results for a given program must be deterministic, independent of machine
  speed, analysis order and cache state;

* every implementation must allow at least 256 type function application steps
  (how steps are counted is implementation-defined);

* beyond the implementation-defined fuel range the type expression is in
  **undefined behavior**: this PEP does not prescribe its diagnostics, result or
  fallback type. Implementations should prefer a diagnostic over silently
  producing a wrong type.

Structural recursion on a ``TypeVarTuple`` spine is the recommended idiom and is
guaranteed to decrease in this PEP's examples. General termination is
undecidable; the limit is part of the implementation contract.

A conformance test suite should cover at least:

* single- and multi-argument subscriptions;

* exact, variadic and recursive overload patterns;

* interior variadic slots, empty captures in nested positions, and repeated
  pattern variables (``TypeEq``);

* nested tuple, generic-class, and Callable structural patterns;

* type function application and unpacking in ``tuple[...]`` templates (including
  flattening ``tuple[A, *tuple[B, C]]`` and expanding the empty tuple);

* aliases with concrete and open arguments;

* unmatched overloads, and definition order (use before definition and
  same-module definitions must both work);

* a recursive case of at least 256 steps that must evaluate on every
  implementation;

* interaction with ``Unpack`` of concrete results.

Conformance tests must not depend on behavior beyond the fuel range — that is
undefined behavior. They may also only run on checkers that declare support for
this PEP: a checker that does not implement it silently erases applications to
the class itself (see "Motivation"), which is not a conformance criterion.


Runtime semantics
~~~~~~~~~~~~~~~~~

This PEP does not change CPython or the runtime behavior of ``__class_getitem__``.
``TypeFormTuple`` is a special form in ``typing`` (a sibling of ``TypeForm``; older
Python versions get it from ``typing_extensions``) and changes no runtime
behavior. Runtime implementations may return real type form objects; static
checkers trust the declared signatures and never execute implementations.


Examples
--------


`TypeFunction`: a non-normative documentation convention
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The protocol below is **not** part of this PEP; it is only how the examples and
documentation spell "a type function as a bound". Checkers recognise the
structure, not the name (see "Type function application").

.. code-block:: python

    class TypeFunction(Protocol):
        @classmethod
        def __class_getitem__(cls, args: Any) -> TypeForm[Any]: ...


`ToList`: one argument
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    class ToList:
        @classmethod
        def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[list[T]]:
            return list[T]

``ToList[int]`` evaluates to ``list[int]``.


`Foreach`: variadic map
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    class Foreach:
        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction, First, *Rest](
            cls, args: TypeFormTuple[Func, First, *Rest]
        ) -> TypeForm[tuple[Func[First], *Foreach[Func, *Rest]]]: ...

        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction](
            cls, args: TypeForm[Func]
        ) -> TypeForm[tuple[()]]: ...

        @classmethod
        def __class_getitem__(cls, args: Any) -> Any:
            args: tuple[Any, ...] = (
                args if isinstance(args, tuple) else (args,)
            )
            func, *types = args
            if not types:
                return tuple[()]
            forms = tuple(func[t] for t in types)
            return tuple[forms]

The runtime bodies above are illustrative. ``list[T]`` is valid as written and
needs no ``# type: ignore``; only dynamic construction such as ``tuple[forms]`` may
require a cast or a ``# type: ignore`` from a checker. The static semantics does
not depend on the body.

Evaluations:

.. code-block:: python

    Foreach[ToList, int, str]        # tuple[list[int], list[str]]
    Foreach[ToList, int, str, bytes] # tuple[list[int], list[str], list[bytes]]


`Fold`: variadic reduction
~~~~~~~~~~~~~~~~~~~~~~~~~~

``Foreach`` maps; ``Fold`` reduces. Both use the same two rules — a type-variable
application and template recursion:

.. code-block:: python

    class ToUnion:
        @classmethod
        def __class_getitem__[T1, T2](
            cls, args: TypeFormTuple[T1, T2]
        ) -> TypeForm[T1 | T2]: ...


    class Fold:
        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction, First, Second, *Rest](
            cls, args: TypeFormTuple[Func, First, Second, *Rest]
        ) -> TypeForm[Fold[Func, Func[First, Second], *Rest]]: ...

        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction, Last](
            cls, args: TypeFormTuple[Func, Last]
        ) -> TypeForm[Last]: ...

        @overload
        @classmethod
        def __class_getitem__[Func: TypeFunction](
            cls, args: TypeForm[Func]
        ) -> TypeForm[Never]: ...

        @classmethod
        def __class_getitem__(cls, args: Any) -> Any:
            raise NotImplementedError


    type Unions[*Ts] = Fold[ToUnion, *Ts]

Evaluations:

.. code-block:: python

    Fold[ToUnion, int, str]        # int | str
    Fold[ToUnion, int, str, bytes] # int | str | bytes
    Unions[int, str]               # int | str
    Unions[int]                    # int
    Fold[ToUnion]                  # Never

The fold is left-associative: each step applies ``Func`` to the accumulator and
the next element, so ``Fold[ToUnion, int, str, bytes]`` becomes
``ToUnion[ToUnion[int, str], bytes]``. Note that ``T1 | T2`` parses as a union node
rather than a named type, so substitution must recurse into union items; the
reference implementation evaluates ``UnionType`` in both templates and payloads.

With no operands there is nothing to combine, so the result is the empty
union: ``Fold[ToUnion]`` is ``Never``, and ``Unions[*Ts]`` with an empty ``Ts`` is
uninhabited rather than an error. Type functions that require at least one
operand can enforce that in their own signature, as ``def choose[T, *Ts](...)``
does in the example below.


Unpacking a concrete result
~~~~~~~~~~~~~~~~~~~~~~~~~~~

No special rule is needed: once an application evaluates to a tuple type,
ordinary ``Unpack`` applies.

.. code-block:: python

    type Concrete = tuple[*Foreach[ToList, int, str]]
    # tuple[list[int], list[str]]


Peano numerals
~~~~~~~~~~~~~~

Data and functions stay separate: ``Zero``/``Succ[N]`` are ordinary generic classes,
and addition recurses on its first operand. Beyond the rules above, the only
thing this exercises is structural matching of a pattern such as ``Succ[N]``.

.. code-block:: python

    class Zero: ...
    class Succ[N]: ...

    class Add:
        @overload
        @classmethod
        def __class_getitem__[M](cls, args: TypeFormTuple[Zero, M]) -> TypeForm[M]: ...

        @overload
        @classmethod
        def __class_getitem__[N, M](
            cls, args: TypeFormTuple[Succ[N], M]
        ) -> TypeForm[Succ[Add[N, M]]]: ...

Evaluations, where a number is the length of its ``Succ`` chain:

.. code-block:: python

    Add[Zero, Zero]                                 # Zero
    Add[Zero, Succ[Succ[Zero]]]                     # Succ[Succ[Zero]]
    Add[Succ[Succ[Zero]], Zero]                     # Succ[Succ[Zero]]
    Add[Succ[Succ[Zero]], Succ[Succ[Succ[Zero]]]]   # five

``Mul`` needs nothing new: its result template calls ``Add`` (``Add[M, Mul[N, M]]``),
which also shows nesting inside another application. Addition spends one step
per ``Succ`` of its first operand, so products in the low hundreds approach the
256-step floor — a useful reminder that the fuel bound is a real constraint
rather than a formality.

``Zero`` may also be a PEP 661 sentinel (``Zero = sentinel("Zero")``): a sentinel is
a singleton value that is also usable as a type, so it needs no class of its
own. Nothing in this PEP depends on that choice; it only shows that the two
features compose.


Predicates and conditionals
~~~~~~~~~~~~~~~~~~~~~~~~~~~

A predicate is a type function whose result is a boolean literal, and a
conditional selects a branch from it:

.. code-block:: python

    class IsZero:
        @overload
        @classmethod
        def __class_getitem__(cls, args: TypeForm[Zero]) -> TypeForm[Literal[True]]: ...

        @overload
        @classmethod
        def __class_getitem__[N](
            cls, args: TypeForm[Succ[N]]
        ) -> TypeForm[Literal[False]]: ...

    class If:
        @overload
        @classmethod
        def __class_getitem__[A, B](
            cls, args: TypeFormTuple[Literal[True], A, B]
        ) -> TypeForm[A]: ...

        @overload
        @classmethod
        def __class_getitem__[A, B](
            cls, args: TypeFormTuple[Literal[False], A, B]
        ) -> TypeForm[B]: ...

.. code-block:: python

    If[IsZero[Zero], int, str]         # int
    If[IsZero[Succ[Zero]], int, str]   # str

Two consequences of the rules above are worth spelling out. First, an argument
may itself be an application (``IsZero[Zero]`` inside ``If``), so arguments are
evaluated before the outer overload is matched. Second, a predicate needs
equality, and the repeated-variable rule expresses it directly:

.. code-block:: python

    class TypeEq:
        @overload
        @classmethod
        def __class_getitem__[T](
            cls, args: TypeFormTuple[T, T]
        ) -> TypeForm[Literal[True]]: ...

        @overload
        @classmethod
        def __class_getitem__[A, B](
            cls, args: TypeFormTuple[A, B]
        ) -> TypeForm[Literal[False]]: ...

The first overload binds ``T`` to the first argument and accepts the second only
when it is structurally identical; the second overload is the fallback. Alias
targets are normalized, so ``TypeEq[Some, tuple[A, B, C]]`` is true when ``Some``
expands to that tuple. Equality of encoded values remains useful for recursion
(``Eq[Succ[N], Succ[M]]`` reduces to ``Eq[N, M]``), but the repeated-variable rule
is the general primitive.


Structural selection
~~~~~~~~~~~~~~~~~~~~

A nested tuple pattern and the same sequence rule implement C++-style index
selection (``Get`` is the tuple-index type function used in the Peano examples):

.. code-block:: python

    class Select:
        @overload
        @classmethod
        def __class_getitem__[*Values](
            cls, args: TypeFormTuple[tuple[()], *Values]
        ) -> TypeForm[tuple[()]]: ...

        @overload
        @classmethod
        def __class_getitem__[I, *Idx, T, *Values](
            cls, args: TypeFormTuple[tuple[I, *Idx], T, *Values]
        ) -> TypeForm[
            tuple[Get[I, T, *Values], *Select[tuple[*Idx], T, *Values]]
        ]: ...

With ``Some = tuple[A, B, C]``, the first argument is matched against
``tuple[I, *Idx]``, binding ``I = Literal[2]`` and ``Idx = tuple[Literal[0]]``; the
remaining arguments are captured by ``*Values``. The payload applies ``Get``, then
recurses on the empty index tuple, where the first overload terminates:

.. code-block:: python

    Select[tuple[Literal[2], Literal[0]], *Some]
    # -> tuple[C, A]

This is the direct analogue of an unrolled ``std::index_sequence`` loop and shows
why nested sequence matching and a fixed, ordered matching relation are both
required.


Backward Compatibility
----------------------

The rule is opt-in via the ``TypeForm`` return annotation. Classes that do not
declare such an overload are unaffected; in particular, ordinary ``Generic``
classes still return ``_GenericAlias``-like objects and keep their current
specialization behavior. Classes that already annotate ``__class_getitem__`` as
returning ``TypeForm[...]`` but rely on the current (uninterpreted) behavior may
observe a change; such uses are expected to be rare and can be migrated.


How to Teach This
-----------------

Three steps are recommended:

1. **One argument**: ``ToList[int]`` is ``list[int]``. Only one rule is needed: the
   return annotation of ``__class_getitem__`` is the evaluation rule.

2. **Argument lists and patterns**: ``TypeForm[T]`` describes one argument,
   ``TypeFormTuple[...]`` describes the argument list; at runtime ``C[X]`` receives
   ``X``, not ``(X,)``, which is exactly why two spellings are needed.

3. **Templates**: ``F[A]`` means application and ``tuple[..., *T, ...]`` means
   splicing; use ``Foreach`` to demonstrate recursion and the ``tuple[()]`` base
   case.

4. **Composition**: a result may be consumed as an argument (``If[IsZero[N], A, B]``), which shows that evaluation happens inside-out and that an application
   is just a type.

Advice for library authors:

* Do **not** declare class-level type parameters on a type function class (see
  "Terms"); checkers report an error for that.

* Defining type functions in a separate module is recommended, not required: it
  keeps their signatures complete before use sites (see "Definition order").

* A checker without support for this PEP erases ``C[...]`` to ``C`` (see
  "Motivation"), so ``C`` should at least be harmless as an ordinary type; if
  necessary, give it a protocol that represents "unevaluated", and document that
  the form only carries transformation semantics on checkers that support this
  PEP.

* Ship an equivalent ``TypeAlias`` expansion alongside the public API so users on
  unsupporting environments can write the result by hand.


Reference Implementation
------------------------

This draft is accompanied by a proof-of-concept mypy plugin. It:

* recognises type function classes structurally by their ``TypeForm``-returning
  ``__class_getitem__`` overloads;

* matches ``TypeForm[T]`` and ``TypeFormTuple[...]``, including nested tuple,
  generic-class and Callable patterns, repeated variables, and interior
  variadic captures;

* performs substitution, type function application, tuple-template unpacking and
  alias-use normalization;

* supports concrete applications and keeps open applications opaque;

* evaluates an application at the call site when a generic function's return
  type only becomes concrete after inference. A plugin cannot observe the
  checker's own substitution, so the prototype evaluates the substituted node
  from the call hook instead; a core implementation would evaluate during
  substitution, which also covers the same situation in annotations and class
  bodies.

Being a plugin, it cannot defer annotations, so it supports only the
recommended arrangement in "Definition order" and reports an error when a
signature is not analyzed yet. A core implementation would defer instead.

The [pyright-dtf](https://github.com/yinbailiang/pyright-dtf) prototype
implements the same structural matching relation inside Pyright's evaluator.
Its reference fuel policy allows 4096 application steps by default (overridable
through ``PYRIGHT_DTF_TYPE_FUNCTION_STEP_LIMIT``) and also bounds recursive
evaluation depth; these values are implementation policy, not PEP requirements.
The [pyfunctional](https://github.com/yinbailiang/pyfunctional) repository
contains runnable examples of ``TypeEq``, index sequences, ``IMap``, ``Enumerate``,
``Select``, Peano arithmetic, and runtime/static alignment.

The plugin and the Pyright prototype are evidence that the rule is
implementable; a PEP needs a core implementation in at least one major checker
(and ideally a second). PEP 747 is Final and already implemented by both mypy
and Pyright, so the ``TypeForm`` foundation exists; what this PEP adds is the
evaluation rule on top of it.


Rejected Ideas
--------------


Full higher-kinded types and kind inference
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

This PEP allows applying a type variable in a result template (``Func[First]``),
which is the syntactic shape of higher-kinded types (HKT). But it introduces no
kind system: no kind inference, no partial application, and no constructor
variable in ordinary type positions; ``F[A]`` may appear only in result templates,
and the bound of ``F`` must be a type function class (or a protocol with a
``TypeForm``-returning ``__class_getitem__``). Full HKT remains out of scope.


Executing `__class_getitem__` at type-check time
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Checkers must not run user code. Semantics is declarative: match the declared
patterns and substitute. Runtime implementations may compute arbitrary type
forms, but static evaluation only reads signatures.


`TypeForm[tuple[...]]` as the pattern encoding of an argument list
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

It does not describe the runtime argument shape: ``C[X]`` passes ``X``, not ``(X,)``.
More fundamentally, ``TypeForm[X]`` describes the denotation of a type expression,
not its structure; putting a tuple inside ``TypeForm`` mixes "multiple arguments"
with "one tuple argument", and the matching rule cannot tell them apart. In
``args``, this PEP therefore recognises only two pattern spellings,
``TypeForm[T]`` and ``TypeFormTuple[...]``; structural destructuring of a single
tuple argument is out of scope for V1 and left to future work.


Symbolic evaluation of open `TypeVarTuple`
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Applications whose arguments are still open are not normalized. Doing so would
require a neutral application former or a full normalization engine; this is
deferred to future work.


Unpacking non-tuple applications without normalization
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The natural rule is to normalize the operand of ``Unpack`` before checking it.
Special-casing a particular type function name is neither necessary nor
desirable.


Silent erasure to `Any` when evaluation fails
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Another option would be to silently erase the expression to ``Any`` whenever a
checker cannot evaluate it (no implementation of this PEP, no matching
overload, out of fuel). That lets code depending on the transformation pass
without notice, and ``Any`` spreads downstream — far worse than reporting an
error or erasing to the class itself. This PEP therefore specifies: a checker
that supports this PEP **reports an error** in error cases (no matching
overload, out of fuel, invalid shape) and then uses error-recovery ``Any`` as the
subsequent type (the diagnostic has been emitted, so this is not a silent
error); open arguments are not an error and stay opaque; a checker without
support erases to the class ``C``, so code that depends on the result gets a type
mismatch at the use site (see "Motivation").


Standardizing `TypeFunction` in `typing`
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``TypeFunction`` is only a documentation convention for "a type function as a
bound": any object with a ``TypeForm``-returning ``__class_getitem__`` can serve as
that bound, and structural recognition suffices. Standardizing it would suggest
a kind system for constructors and would force unrelated modules to import it.
This PEP therefore adds only ``TypeFormTuple`` to ``typing`` (a sibling of
``TypeForm``) and leaves ``TypeFunction`` to libraries and documentation.


Acknowledgments
---------------

This draft builds on PEP 560, PEP 646, PEP 681, PEP 695 and PEP 747, and on the
discussions in ``python/typing#548`` (Higher-Kinded TypeVars). The
proof-of-concept implementation and the ``Foreach`` example were developed and
tested with mypy 2.4.1 and Pyright 1.1.414 on Python 3.15.
