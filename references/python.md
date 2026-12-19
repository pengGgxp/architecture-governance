# Python 依赖方向检查

先用项目的模块契约确认**调用方、允许的公开入口和例外范围**，再选证据。Python 静态导入图不能证明事务、授权或运行时绑定正确，也不能代替维护者裁决。

## 工具怎么选

| 情形 | 优先取证方式 |
| --- | --- |
| 项目已有架构检查或导入契约 | 先跑现有只读检查，核对扫描根、规则、过滤与例外；用改动前快照对比身份，不刷新基线掩盖新增。 |
| 只查几个直接导入，或演示前后静态依赖差异 | 搜索并人工核对，或运行下方标准库采样示例。不要为此新增一套治理框架。 |
| 需要长期维护分层契约、依赖环或展示全项目导入图 | 评估已有环境中是否有 Import Linter（导入契约）或 Grimp（导入图）；核对包布局、第三方依赖和解析局限后，再决定是否引入。不要为一次审查擅自安装或设门禁。 |
| 容器注入、入口点、动态导入、配置注册、重新导出或运行时行为 | 追踪实际装配与调用方；必要时用项目既有的隔离测试验证，记录未覆盖路径。 |

## 离线示例

在本项目根运行（Python 3.10+，仅标准库，不安装依赖）：

```console
python -B scripts/python_edges.py examples/python/after --before examples/python/before --forbid domain:infra
python -B scripts/python_edges.py examples/python/after
python -B -m unittest discover -s tests -p test_python_edges.py -v
```

先准备改前和改后两份可读源码目录，传入相同的导入布局。`ROOT` 含 `__init__.py` 时，使用根的目录名作为最外层包名：例如扫描 `app/` 时写 `--forbid app.domain:app.infra`，且对比快照的包根目录也应名为 `app/`。否则，`ROOT` 本身只作为导入根，不计入模块名。`src` 布局通常指定 `src/` 而非仓库根；多个导入根需分别判断，不能假设自动合并。`--forbid SOURCE:TARGET` 可重复，按完整模块名或点边界的前缀匹配，例如 `infra` 包含 `infra.store`，不包含 `infrared`。

- 标准输出为 JSON。`rules` 列出实际使用的规则；`current`、`before` 分别包含 `edges`、`violations`、`unresolved`、`coverage_warnings`。省略 `--before` 时，`before` 和三个差异字段为 `null`；省略 `--forbid` 时，只采样，不生成禁向发现。
- `new`、`removed`、`unchanged` 比较匹配规则的 `(source, target)` 身份；同一边命中多条规则只列一次，并附 `rules` 与文件、行号。行号移动不是新增或移除；`unchanged` 使用当前定位，可对照 `before` 检查是否多了调用位置。该字段不表示依赖没有加深。若任一快照覆盖不足，所谓「移除」只表示不再被当前采样识别，并不证明已修复。
- 夹具禁向数量前后各 1，定位都在业务模块第 8 行；`domain.service → infra.legacy` 移除，`domain.service → infra.replacement` 新增。不能凭数量相同放行。
- 退出码 `0` 表示生成了报告，即使发现禁向、解析失败或覆盖警告；`2` 表示参数无效、扫描根不存在、不是目录或无法读取，错误写到标准错误。不修改文件、不执行目标源码、不建立基线、不作 CI 或提交门禁。

## 覆盖与局限

采样器通过 `ast` 扫描根下 `.py`，不调用 Python 的实际导入器，不读取 `sys.path`、项目配置或忽略规则。目录路径用于推断规则包或命名空间包。它识别普通与相对导入；`from pkg import name` 优先匹配已索引的 `pkg.name`，否则只记录可识别的 `pkg`，把成员来源留待人工确认。`unresolved` 还包括未索引模块（可能是标准库、第三方、根外源码或拼写错误）、超出扫描根的相对导入和有歧义的目标。它不跟踪重新导出、实际符号来源、隐式父包初始化或包加载顺序。

`coverage_warnings` 记录常见动态导入/执行调用（如 `importlib.import_module`、它的简单导入别名、`__import__`、`exec`）、通配导入、语法/编码错误和跳过的路径。动态调用只靠名称辨认，未做作用域或数据流分析，可能有漏报或误报；例如封装加载器、入口点、分发配置和更复杂的别名必须另查。AST 也不验证所有编译和运行时约束。条件分支、函数体和 `TYPE_CHECKING` 内的静态导入均列入，不能据此推断运行时一定加载。链接及 Windows 目录联接不递归，扩展模块与 `.pyi` 不扫描。即使禁向发现和警告都为空，也只能说这次静态采样未报告，不能判定架构通过。
