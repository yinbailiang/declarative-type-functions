# PEP 9999 — 通过返回 `TypeForm` 的 `__class_getitem__` 实现类型函数

*草案 — 尚未提交。本文是以 PEP 结构撰写的设计草案；为便于评审而用 Markdown 书写，
正式提交前应转换为 reStructuredText。*

| 字段（Field） | 取值（Value） |
| --- | --- |
| PEP | 9999（占位） |
| Title（标题） | 通过返回 `TypeForm` 的 `__class_getitem__` 实现类型函数 |
| Author（作者） | yin_bailiang（草案） |
| Sponsor（赞助者） | 待定 |
| Discussions-To（讨论地址） | 待定 |
| Status（状态） | 草案（Draft） |
| Type（类型） | 标准跟踪（Standards Track） |
| Topic（主题） | 类型标注（Typing） |
| Requires（依赖） | PEP 560、PEP 646、PEP 695、PEP 747 |
| Created（创建日期） | 2026-12-13 |
| Python-Version（Python 版本） | 3.16（暂定；纯类型检查器语义） |

## 摘要

本 PEP 规定了类型表达式中的类下标（`A[X1, ..., Xn]`）在静态上的含义：只要该类所
选中的 `__class_getitem__` 重载被标注为返回 `TypeForm[R]`。对于这类类（下称**类型
函数类**，type function class），该下标表达式表示在代入所声明的模式绑定之后的 `R`。
这样一来，各库就能定义类型级函数，包括对元组的变长映射，而既不需要引入高阶类型，也
不需要在类型检查期执行用户代码。

本特性是声明式的：类型检查器匹配所声明的重载模式并代入类型实参，永不调用运行时实现。
本版本的求值是**基项的（ground）**：仅当所有类型实参都是具体的（concrete）时才进行
求值。带开放类型变量的应用保持不透明（或产生一条诊断），符号求值明确不在本 PEP 的
范围之内。

## 动机

Python 的类型系统已经包含若干由检查器定义的特殊形式，例如 `Annotated`、`Literal`、
`ClassVar`、`Required` 与 `ReadOnly`。库无法定义新的特殊形式。当某个库需要一种类型级
的变换时，它要么依赖检查器插件（无法跨检查器工作），要么生成大量组合爆炸的桩文件。

在运行时，`A[X]` 已经表示 `A.__class_getitem__(X)`（PEP 560），各库广泛使用这一钩子
（pydantic、SQLAlchemy、attrs、cattrs 等）。PEP 747（`TypeForm`）已是 Final，自
Python 3.15 起可用；它提供了描述类型表达式之类型的手段，从而可以写出类型级函数的
*签名*：

```python
@classmethod
def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[list[T]]: ...
```

缺失的最后一块，是把这类类的下标在静态上变成其 `TypeForm` 所描述结果的规则。本 PEP
提供该规则。

这一层没有可复用的既有机能：`TypeForm` 只描述“值已经是类型表单”的情形，而“把类型
函数应用于实参”在现有检查器中并不存在。例如 `ToList[int]` 会被 mypy 拒绝
（`The type "type[ToList]" is not generic and not indexable`），因此
`e: TypeForm[list[int]] = ToList[int]` 无法成立。这条规则必须在检查器核心里定义，
而不是仅靠注解描述。

本特性是**渐进式**的：不实现本 PEP 的检查器无需做任何事——它会把 `C[X1, ..., Xn]`
当作普通的 `__class_getitem__` 调用，得到未特化的类 `C`（实测 Pyright 1.1.414：
`Foreach[ToList, int, str]` 求值为 `Foreach`，`ListBox[int]` 求值为 `ListBox`，且
不产生诊断）。代码因此仍能在旧检查器上通过，只是类型级变换不发生。这种降级之所以
可接受，正是因为类型函数类不得是泛型类（见「术语」）：擦除后的 `C` 是一个含义稳定的
非参数化类型，不会与类特化混淆。擦除为 `C` 而不是 `Any` 是刻意的：**不依赖变换结果的
代码可以继续通过；依赖变换结果的代码会在使用点得到类型不匹配的诊断，而不是静默地
得到一个错误的类型**。

一个代表性的用例是对类型元组的变长映射：

```python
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
```

这无法仅用 `TypeVarTuple` 表达：PEP 646 能解包一个元组类型，却无法对每个元素应用一个
类型构造器。它也无法用普通的泛型别名表达，因为 Python 没有类型级的 lambda。一条小的、
声明式的规则就足以覆盖这一类变换。

## 设计理由（Rationale）

### 复用现有机制

本提案不新增任何语法，也不改变任何运行时行为。它复用了：

* `__class_getitem__` 与下标操作（PEP 560）；
* 类型形参语法与惰性别名（PEP 695）；
* `TypeVarTuple` 与 `Unpack`（PEP 646）；
* `TypeForm`（PEP 747）。

唯一新增的规范性内容，是求值规则，以及一小套用于类型级应用与元组拼接的标准词汇。

`TypeFormTuple` 不是新机制，而是 `TypeForm` 的同层补充：运行时 `C[X]` 传入的是 `X`
而不是 `(X,)`，因此“单个类型表单”与“类型表单组成的实参列表”必须有两种拼写。把后者
放在 `typing` 里（而不是库标记或普通 `Protocol`）是为了让两个拼写同源、可按名字识别，
避免检查器按第三方库名特判。

### 基项、封闭的求值

仅当所有实参都是具体的时候才进行求值。这使该特性确定、可缓存，并且在不同检查器之间
可实现。它也限定了影响范围：库可以定义有限的类型变换，但无法编码任意符号式的类型级
程序。开放应用是本 PEP 的非目标。

### 基于标记的语义已有先例

PEP 681 表明，库可以用一个标记加上规定形状的签名来声明检查器语义。本 PEP 沿用同一
模型：返回标注 `TypeForm[R]` 就是让某个类选择启用类型函数语义的标记。

## 规范（Specification）

### 术语

**类型函数类（type function class）**：一个类，它有一个或多个 `__class_getitem__`
重载，其返回标注形如 `TypeForm[R]`。类型函数类**不得声明类级类型形参**（即不得是
泛型类）：类形参表示特化，而 `args` 模式形参表示类型函数应用，两者是互不兼容的机制；
同时出现时，`C[X]` 的静态含义会在检查器之间分叉（见「动机」中的渐进式降级）。检查器
遇到返回 `TypeForm[...]` 但同时声明了类形参的类，应当报错。

**类型函数重载（type function overload）**：这样一个重载。它的 `args` 形参是关于下标
实参的一个*模式*：

* `TypeForm[T]` 匹配单个下标实参。`T` 可以是类型变量、具体类型，或者
  `tuple[T, *Rest]`、`Box[T, *Rest]` 这样的嵌套结构模式；类型变量则绑定到该实参
  所指称的实体。
* `TypeFormTuple[T1, ..., Tn]` 匹配**下标实参列表**。最多只能出现一个 `*Ts`，位置
  不限。它前面的固定槽位和后面的固定槽位分别按位置匹配；`*Ts` 捕获两者之间的零个
  或多个实参。槽位本身也是模式：可以是泛型类（`Box[T, *Ts]`）、元组
  （`tuple[T, *Ts]`）或 `Callable`，匹配会递归进入其内部结构。`TypeFormTuple` 是
  “由类型表单构成的实参列表”的静态拼写，其元素语义为
  `tuple[TypeForm[T1], ..., TypeForm[Tn]]`。

订阅点不可能有 0 个实参：`C[]` 是语法错误，`C[()]` 是“一个空元组实参”。因此只有
`*Ts` 一个槽位的 `TypeFormTuple[*Ts]` 在捕获为空时不匹配任何可由源码写出的订阅；它
只可能作为内部代换的中间态出现，本 PEP 不赋予其语义。若 `*Ts` 两侧有固定槽位，空
捕获是允许的：`TypeFormTuple[T, *Ts, U]` 匹配 `(A, B)` 时，`T = A`、`U = B`、
`Ts` 为空。

静态计数按**语法实参列表**，而不是运行期形状：`C[X, Y]` 传入元组 `(X, Y)`，`C[X]`
传入 `X`，但 `C[X,]` 静态上是一个实参而运行期传入 `(X,)`。库实现应按 PEP 560 的
规则在运行期归一化。

`TypeFormTuple` 是本 PEP 加入 `typing` 的特殊形式，与 `TypeForm` **同层**：后者描述
单个类型表单，前者描述“由类型表单构成的实参列表”。它不做成库标记或普通 `Protocol`
——两者描述的是紧邻的概念，分到两个模块会割裂语义，并迫使检查器按第三方库名特判；
旧版本 Python 先由 `typing_extensions` 提供。对具体实参，它等价于相应的 `TypeForm`
元组；对开放实参，它保持不透明，并作为模式使用。其运行时取值就是普通的类型对象元组；
这个拼写只是一种静态装置。在 `args` 位置，模式拼写只有 `TypeForm[T]` 与
`TypeFormTuple[...]` 两种。

### 类型位置上的求值

当类型检查器分析类型表达式 `C[A1, ..., An]`，且符号 `C` 解析为一个类型函数类时，它
不把该表达式当作 `C` 的实例，而是执行以下步骤：

1. 使用下文的**结构匹配**关系，选择第一个 `args` 模式与实参元组 `(A1, ..., An)`
   相匹配的类型函数重载。匹配过程会绑定类型变量与类型变量元组。V1 采用有序的、首个
   匹配的派发（first-match dispatch）；基于子类型的派发不属于该匹配关系。绑定把
   类型变量绑定到实参所指称的实体：`args: TypeForm[Func]` 的实参 `ToList` 使 `Func`
   绑定为类型 `ToList`（因而该标注成立：`type[ToList]` 是 `TypeForm[ToList]` 的
   子类型）；`TypeFormTuple[...]` 的每个槽位按同样方式绑定。
2. 把绑定代入该重载的返回类型。
3. 对所得 `TypeForm[R]` 的载荷 `R` 求值：
   * 类型函数应用（`F[A]`）按「类型函数应用」求值；
   * `tuple[...]` 模板中的解包项 `*T` 按「元组模板中的解包」展平；
   * `R` 中嵌套的类型函数应用被递归求值；
   * `TypeForm[R]` 值被解包。
4. 原类型表达式的结果，就是求值后的 `R`。

仅当所选重载与全部实参都是具体的时候，才进行求值。若任一实参是开放的 `TypeVar` 或
`TypeVarTuple`，该表达式就保持为未求值的应用（一个不透明类型），在需要具体类型的位置
使用它时可能产生诊断。

### 结构匹配

匹配是模式类型与实际类型之间的确定、递归关系。它只绑定模式变量，不会对 union 做
分发。

**类型变量。** 模式 `T` 把 `T` 绑定到实际类型。若同一重载中 `T` 再次出现，例如
`TypeFormTuple[T, T]`，则后续出现必须与第一次绑定结构相同。比较前会规范化别名目标；
带界或约束的类型形参必须接受实际类型。这个重复变量规则本身就是类型相等所需的原语，
不需要专门的相等类型函数。

**序列。** 实参列表、元组元素、泛型类型实参和 Callable 参数共用同一条序列规则。
最多只能有一个变长项（`*Ts` 或未打包的 `TypeVarTuple`）；它前面的固定项和后面的
固定项按位置匹配，变长项绑定到捕获项的元组。出现多个变长项时不匹配。只有变长项而
没有固定项时，顶层 `TypeFormTuple` 不允许空捕获（见「术语」）；嵌套的元组、泛型和
Callable 位置允许空捕获。被捕获的元组元素必须是有限的：`tuple[int, ...]` 的元素
这类无界元素不能被 `*Ts` 捕获。被捕获的 Callable 参数必须是普通位置参数。

**泛型类。** 模式类只能匹配同一个泛型类，不能匹配子类或形状相同的无关类。其类型
实参按序列规则递归匹配。未参数化的模式类可以匹配任意特化。元组模式还会区分固定
元素与无界元素。

**Callable。** `Callable[P, R]` 把 `P` 绑定到实际参数列表，再匹配 `R`。具体模式按
位置匹配参数类别和类型；变长 `TypeVarTuple` 捕获剩余的普通位置参数。
`Callable[..., R]` 忽略参数列表，只匹配 `R`。

**字面量与 union。** 字面量值必须完全相同：`Literal[0]` 不匹配 `Literal[False]`
或 `int`。union 模式或实际类型只有在两个 union 结构完全相同时才匹配；V1 不跨
union 成员分发变量。实际类型为 `Any` 或 `Unknown` 时可以匹配具体模式，但不引入
绑定；类型变量模式则像普通实际类型一样绑定它们。

开放类型变量和类型变量元组可以在匹配时被绑定，不会使模式失败；它们会使结果应用
保持开放，因此求值保持不透明（见「类型位置上的求值」）。匹配从不猜测类型，也不做
符号代换。

### 类型函数应用

结果模板中的类型变量可以被应用。若 `F` 是类型函数类，或 `F` 的界是一个类型函数类
（或一个声明了返回 `TypeForm` 的 `__class_getitem__` 的协议），则 `F[A]` 表示把 `F`
（或其当前绑定）所表示的类型函数应用于实参 `A`；`F[A, B]` 等价于以 `(A, B)` 作为
实参列表的应用。代换先于求值发生，因此 `Foreach` 的模板 `Func[First]` 在
`Func = ToList`、`First = int` 时就是 `ToList[int]`。

`TypeFunction` 不是本 PEP 的规范名字：它只是文档中的**表意约定**——任何具有返回
`TypeForm` 的 `__class_getitem__` 的对象都可以充当“类型函数”的界，检查器按结构
识别。标准库不提供这个名字，也不因此引入构造器的 kind。

应用只允许出现在结果模板（`TypeForm[R]` 的载荷 `R`，包括别名目标的模板）中，不得
出现在普通类型位置。求值时 `F` 必须已绑定到具体的类型函数类，否则检查器报错。本 PEP
不做 kind 推断，也不支持部分应用。

概念验证实现无法在类作用域内可靠解析类型形参，因此在类作用域中书写 `F[A]` 是 V1 的
已知限制；函数与别名的类型形参作用域不受影响。

### 元组模板中的解包

结果模板（`TypeForm[R]` 中的 `R`）里的 `tuple[...]` 支持解包项 `*T`。求值时把元组
模板展平成平坦的元组类型：

1. 先求值 `T`。
2. 若 `T` 求值为元组类型 `tuple[X1, ..., Xm]`，则把 `X1, ..., Xm` 依次拼入外层；若某个
   `Xi` 自身仍是解包项，则递归展开。
3. 若 `T` 是尚未求值的类型函数应用，则先求值该应用，再按第 2 条拼接。因此
   `tuple[ToList[int], *Foreach[ToList, str]]` 合法：先求出 `Foreach` 的元组结果，
   再拼接。
4. 空元组 `tuple[()]` 展开为零个元素。
5. 结果总是平坦的元组类型：`tuple[A, *tuple[B, C]]` 求值为 `tuple[A, B, C]`，
   不保留未求值的 `Unpack`。

解包只在作为结果模板的 `tuple[...]` 中按上述规则处理；在普通类型位置，`Unpack` 仍
遵循 PEP 646 的既有规则。

### 别名

PEP 695 的类型别名是惰性的。若别名目标中包含类型函数应用，别名展开会把别名实参代入
目标。若代入后的应用具有具体实参，检查器对其求值；若仍为开放，则保持不透明。这样
就可以写出

```python
type List[*Ts] = Foreach[ToList, *Ts]

type IntStr = List[int, str]   # tuple[list[int], list[str]]
```

而无需在别名定义内部进行符号求值。

### 重载与派发

类型函数重载是有序的。检查器不得仅因这些 `__class_getitem__` 重载在普通值层面的意义
上相互重叠，就拒绝它们；有序匹配是类型函数语义的一部分。若将来发现这过于隐晦，后续
修订可以引入专门的装饰器或标记。

若没有重载匹配，检查器在下标位置报错，并令该表达式求值为 `Any`。若求值超出实现定义
的燃料范围，行为未定义（见「终止性与一致性」）。

### 定义顺序

类型函数就是普通定义，不带任何顺序或导入要求：它可以先用后定义、可以与使用点同处
一个模块，其重载也可以引用该类自身。求值确实需要 `__class_getitem__` 的签名，因此
当检查器在签名尚未完成分析时就遇到使用点时，必须推迟（defer）所在定义并重试，正如
它处理其他依赖顺序的标注那样；不得静默回退为 `Any`。

把类型函数放在被导入的独立模块中**是推荐做法，而非规范要求**：这样使用点被分析时
签名总是完整的，无需推迟。概念验证只支持这种安排（见「参考实现」）。

### 终止性与一致性

燃料机制由实现定义，但必须满足以下约束：

* 实现对同一程序给出的求值结果必须确定，与机器速度、分析顺序和缓存状态无关；
* 任何实现都必须至少允许 256 步类型函数应用（步数如何计算由实现定义）；
* 超过实现定义的燃料范围后，该类型表达式处于**未定义行为**：本 PEP 不规定其诊断、
  求值结果或回退类型。实现应优先给出诊断，而不是静默产生错误的类型。

在 `TypeVarTuple` 骨架上的结构性递归是推荐写法，并且在本 PEP 的示例中保证递减。
一般性的终止问题不可判定；上限的取值属于实现契约的一部分。

一致性（conformance）测试套件至少应覆盖：

* 单实参与多实参下标；
* 精确、变长与递归的重载模式；
* 中间位置的变长槽位、嵌套位置的空捕获，以及重复模式变量（`TypeEq`）；
* 嵌套元组、泛型类与 Callable 的结构模式；
* 类型函数应用，以及 `tuple[...]` 模板中的解包（含 `tuple[A, *tuple[B, C]]`
  的展平与空元组的展开）；
* 具体实参与开放实参的别名；
* 无匹配重载，以及定义顺序（先用后定义与同模块定义都必须可行）；
* 至少 256 步的递归用例必须在任何实现上完成求值；
* 与具体结果的 `Unpack` 的交互。

一致性测试不得依赖超限后的具体行为——那是未定义行为。一致性测试也只能在声明
支持本 PEP 的检查器上运行：未实现它的检查器会把应用静默擦除为类本身（见「动机」），
那不是一致性判据。

### 运行时语义

本 PEP 不改变 CPython，也不改变 `__class_getitem__` 的运行时行为。`TypeFormTuple`
是 `typing` 中的特殊形式（与 `TypeForm` 同层；旧版本 Python 由 `typing_extensions`
提供），不改变任何运行时行为。运行时实现可以返回真实的类型表单对象；静态
检查器信任所声明的签名，永不执行实现体。

## 示例

### `TypeFunction`：非规范的文档约定

下面的协议**不是**本 PEP 的一部分，只是示例与文档中用来表示“类型函数作界”的写法；
检查器按结构识别，而不是按这个名字（见「类型函数应用」）。

```python
class TypeFunction(Protocol):
    @classmethod
    def __class_getitem__(cls, args: Any) -> TypeForm[Any]: ...
```

### `ToList`：单实参

```python
class ToList:
    @classmethod
    def __class_getitem__[T](cls, args: TypeForm[T]) -> TypeForm[list[T]]:
        return list[T]
```

`ToList[int]` 求值为 `list[int]`。

### `Foreach`：变长映射

```python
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
```

以上运行时实现体只是示意性的。`list[T]` 本身合法，无需 `# type: ignore`；只有对
`tuple[forms]` 这类动态构造，检查器才可能要求 cast 或 `# type: ignore`。静态语义
并不依赖实现体。

求值结果：

```python
Foreach[ToList, int, str]        # tuple[list[int], list[str]]
Foreach[ToList, int, str, bytes] # tuple[list[int], list[str], list[bytes]]
```

### `Fold`：变长归约

`Foreach` 做映射，`Fold` 做归约。两者都只用到两条规则——类型变量应用与模板递归：

```python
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
```

求值结果：

```python
Fold[ToUnion, int, str]        # int | str
Fold[ToUnion, int, str, bytes] # int | str | bytes
Unions[int, str]               # int | str
Unions[int]                    # int
Fold[ToUnion]                  # Never
```

折叠是左结合的：每一步把 `Func` 应用于累加器与下一个元素，因此
`Fold[ToUnion, int, str, bytes]` 等价于 `ToUnion[ToUnion[int, str], bytes]`。
注意 `T1 | T2` 解析为联合节点而不是具名类型，代换必须递归进联合的元素；概念验证
实现在模板与载荷两处都处理 `UnionType`。

没有操作数时无可合并，结果是空联合：`Fold[ToUnion]` 即 `Never`；当 `Ts` 为空时
`Unions[*Ts]` 是不可居留类型，而不是错误。要求至少一个操作数的类型函数可以在自己的
签名里约束，如下例中的 `def choose[T, *Ts](...)`。

### 解包具体结果

不需要特殊规则：一旦应用求值为元组类型，普通的 `Unpack` 即可适用。

```python
type Concrete = tuple[*Foreach[ToList, int, str]]
# tuple[list[int], list[str]]
```

### 皮亚诺自然数

数据与函数仍然分离：`Zero`/`Succ[N]` 是普通泛型类，加法在第一个操作数上递归。除了
前面的规则，这个例子唯一额外用到的就是 `Succ[N]` 这种**结构性模式匹配**。

```python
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
```

求值结果，其中数就是 `Succ` 链的长度：

```python
Add[Zero, Zero]                                 # Zero
Add[Zero, Succ[Succ[Zero]]]                     # Succ[Succ[Zero]]
Add[Succ[Succ[Zero]], Zero]                     # Succ[Succ[Zero]]
Add[Succ[Succ[Zero]], Succ[Succ[Succ[Zero]]]]   # 五
```

`Mul` 不需要任何新东西：它的结果模板调用 `Add`（`Add[M, Mul[N, M]]`），顺带展示了
在另一个应用内部嵌套求值。加法按第一个操作数的 `Succ` 数消耗步数，因此百量级的乘积就
会接近 256 步下限——这提醒我们燃料上限是真实约束，而不是形式条款。

`Zero` 也可以写成 PEP 661 的 sentinel（`Zero = sentinel("Zero")`）：sentinel 是既可作
值、又可作类型的单例，所以无需为它专门定义一个类。本 PEP 不依赖这个选择，列出它只是
说明两个特性可以叠加。

### 谓词与条件分支

谓词是返回布尔字面量的类型函数，条件分支则根据它选择结果：

```python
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
```

```python
If[IsZero[Zero], int, str]         # int
If[IsZero[Succ[Zero]], int, str]   # str
```

前面的规则在这里有两个直接后果。其一，**实参本身可以是应用**（`If` 里的
`IsZero[Zero]`），因此求值实参要先于匹配外层重载。其二，让 `If` 有用的是**谓词**，
而谓词需要判断相等。重复变量规则可以直接表达它：

```python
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
```

第一个重载把 `T` 绑定到第一个实参，并且只在第二个实参与其结构完全相同时接受；第二个
重载是兜底。别名目标会被规范化，所以当 `Some` 展开为 `tuple[A, B, C]` 时，
`TypeEq[Some, tuple[A, B, C]]` 为真。结构编码的相等判断仍然适合递归场景
（`Eq[Succ[N], Succ[M]]` 归约为 `Eq[N, M]`），但重复变量规则是更通用的原语。

### 结构化选择

嵌套元组模式加上同一套序列规则，可以实现 C++ 风格的索引选择（`Get` 是皮亚诺
示例中的元组索引类型函数）：

```python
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
```

若 `Some = tuple[A, B, C]`，第一个实参匹配 `tuple[I, *Idx]`，绑定
`I = Literal[2]`、`Idx = tuple[Literal[0]]`；其余实参由 `*Values` 捕获。模板先应用
`Get`，再对空索引元组递归，由第一个重载终止：

```python
Select[tuple[Literal[2], Literal[0]], *Some]
# -> tuple[C, A]
```

这正是一个展开后的 `std::index_sequence` 循环，也说明嵌套序列匹配与固定、有序的
匹配关系缺一不可。

## 向后兼容性

该规则通过 `TypeForm` 返回标注来选择启用（opt-in）。没有声明此类重载的类不受影响；
尤其是普通的 `Generic` 类仍返回类似 `_GenericAlias` 的对象，并保持当前的实例化
（specialization）行为。那些已经为 `__class_getitem__` 标注返回 `TypeForm[...]`、
但依赖当前（未被解释的）行为的类，可能会观察到变化；这类用法预计很少，并且可以迁移。

## 如何教授（How to Teach This）

建议按三步讲解：

1. **单实参**：`ToList[int]` 就是 `list[int]`。只需要理解一条规则：`__class_getitem__`
   的返回标注就是求值规则。
2. **实参列表与模式**：`TypeForm[T]` 描述单个实参，`TypeFormTuple[...]` 描述实参列表；
   运行时 `C[X]` 传入的是 `X` 而不是 `(X,)`，这正是需要两种拼写的原因。
3. **模板**：`F[A]` 表示应用，`tuple[..., *T, ...]` 表示拼接；用 `Foreach` 演示递归与
   `tuple[()]` 终止。
4. **组合**：结果可以作为实参再被消费（`If[IsZero[N], A, B]`），这说明求值是自内向外
   的，并且一个应用本身就是一个类型。

对库作者的建议：

* 类型函数类**不要**声明类级类型形参（见「术语」）；检查器会对此报错。
* 把类型函数声明放在独立模块是推荐做法而非要求，这样使用点分析时签名已经就绪
  （见「定义顺序」）。
* 未实现本 PEP 的检查器会把 `C[...]` 擦除为 `C`（见「动机」），因此 `C` 作为普通类型
  应至少无害；必要时让它实现一个表示“未求值”的协议，并在文档里说明该形式只在支持
  本 PEP 的检查器上具有变换语义。
* 对外 API 建议同时给出等价的 `TypeAlias` 展开示例，方便用户在不支持的环境中手写结果。

## 参考实现

本草案附带一个概念验证（proof-of-concept）的 mypy 插件。它：

* 按“`__class_getitem__` 重载返回 `TypeForm`”这一结构特征识别类型函数类；
* 匹配 `TypeForm[T]` 与 `TypeFormTuple[...]`，包括嵌套元组、泛型类、Callable、
  重复变量与中间位置的变长捕获；
* 执行代换、`Apply`/`Spread` 求值与别名使用点的规范化；
* 支持具体应用，并把开放应用保持为不透明；
* 当泛型函数的返回类型只在推断之后才变具体时，在调用点对其求值。插件无法观察到
  检查器自身的代换过程，因此原型改为在调用钩子里对已代入的节点求值；核心实现应当
  在代换时求值，这样标注与类体中的同类情形也能覆盖。

作为插件，它无法推迟（defer）标注，因此只支持「定义顺序」中的推荐安排；签名尚未
完成分析时它会报错。核心实现应当改为推迟。

[pyright-dtf](https://github.com/yinbailiang/pyright-dtf) 原型在 Pyright
evaluator 中实现了同一套结构匹配关系。其参考燃料策略默认允许 4096 步应用（可通过
`PYRIGHT_DTF_TYPE_FUNCTION_STEP_LIMIT` 覆盖），并限制递归求值深度；这些值属于
实现策略，而非 PEP 要求。[pyfunctional](https://github.com/yinbailiang/pyfunctional)
仓库提供了可运行的 `TypeEq`、索引序列、`IMap`、`Enumerate`、`Select`、皮亚诺算术
以及运行时/静态对齐示例。

插件与 Pyright 原型都是该规则可实现性的证据；而一个 PEP 需要在至少一个主流检查器中
提供核心实现（理想情况下还应有第二个）。PEP 747 已是 Final，且 mypy 与 Pyright 都已
实现，因此 `TypeForm` 基础已经就位；本 PEP 增加的是其上的**求值规则**。

## 被否决的想法

### 完整的高阶类型与 kind 推断

本 PEP 允许在结果模板中应用类型变量（`Func[First]`），这是高阶类型（HKT）的语法特征。
但它不引入 kind 系统：不做 kind 推断、不支持部分应用、不允许构造器变量出现在普通
类型位置；`F[A]` 只允许出现在结果模板中，且 `F` 的界必须是类型函数类（或有返回
`TypeForm` 的 `__class_getitem__` 的协议）。完整的
HKT 仍不在范围内。

### 在类型检查期执行 `__class_getitem__`

检查器不得运行用户代码。其语义是声明式的：匹配所声明的模式并代换。运行时实现可以计算
任意类型表单，而静态求值只读取签名。

### 用 `TypeForm[tuple[...]]` 作为实参列表的模式编码

它并不能描述运行时的实参形状：`C[X]` 传入的是 `X`，而不是 `(X,)`。更根本的是，
`TypeForm[X]` 描述的是类型表达式求值后的指称，而不是它的结构；把元组塞进 `TypeForm`
就同时混合了“多个实参”与“一个元组实参”两种含义，匹配规则无法区分。因此 `args`
位置只承认 `TypeForm[T]` 与 `TypeFormTuple[...]` 两种模式拼写；对单个元组实参做
结构性拆解不在 V1 范围内，留待后续工作。

### 对开放 `TypeVarTuple` 做符号求值

不尝试规范化那些实参仍开放的应用。要做到这一点，需要一个中性的应用构造子或完整的
规范化引擎；这被推迟到未来工作。

### 不做规范化就解包非元组的应用

自然的规则是：在检查 `Unpack` 之前先规范化其操作数。专门为某个类型函数名开设特例，
既不必要也不可取。

### 无法求值时静默擦除为 `Any`
另一种做法是：只要检查器无法求值（未实现本 PEP、无匹配重载、燃料超限），就把表达式
静默擦除为 `Any`。这会让依赖变换结果的代码无声通过，`Any` 还会传染到下游——比报错
或擦除为类本身差得多。本 PEP 因此规定：支持本 PEP 的检查器在属于错误的情形（无匹配
重载、燃料超限、非法形态）**报错**，并以错误恢复型的 `Any` 作为后续类型（诊断已经
发出，不构成静默错误）；开放的实参不是错误，而是保持不透明；未实现本 PEP 的检查器
则擦除为类 `C`，依赖结果的代码会在使用点得到类型不匹配的诊断（见「动机」）。

### 把 `TypeFunction` 标准化进 `typing`

`TypeFunction` 只是描述“类型函数作界”的表意约定：任何具有返回 `TypeForm` 的
`__class_getitem__` 的对象都可以充当这个界，检查器按结构识别即可。把它标准化会让人
误以为存在构造器的 kind 系统，也会让不相关的模块被迫导入它。因此本 PEP 只向 `typing`
添加 `TypeFormTuple`（与 `TypeForm` 同层），`TypeFunction` 留在库与文档侧。

## 致谢

本草案建立在 PEP 560、PEP 646、PEP 681、PEP 695 与 PEP 747 之上，也建立在
`python/typing#548`（Higher-Kinded TypeVars）中的讨论之上。概念验证实现与 `Foreach`
示例是在 Python 3.15 上、使用 mypy 2.4.1 与 Pyright 1.1.414 开发并测试的。
