# Architecture Governance · v1.0.0

面向软件项目的中文架构治理 Skill：从职责、依赖、公开契约和行为证据出发，先看清现状，再治理单个边界。适用于新项目设计、存量审计、增量重构、补丁评审和验收；不规定全仓布局或技术栈。

开源许可：[MIT](LICENSE)。

## 开始使用

1. 直接让助手按路径读取 [`SKILL.md`](SKILL.md)，并说明目标项目根、任务目标、读写范围和验收要求。也可复制整个本目录（不含 `.git`），从副本读取；保留相对目录结构。
2. 用自然语言或模式名发起任务。例如：“以 `audit` 模式只读审计 `<项目根>` 的订单模块。复用现有检查，对照当前批准的基线，报告新增越界依赖和无法确认的边；不要改文件。”若要改动，请明确允许的路径、边界及可执行的验证。
3. 按入口的索引查阅所需指南。采用 [项目模板](templates/README.md) 时，只将本次需要的资产放进目标项目，并由该项目维护；有既有规约和工具时先复用。[前端案例](examples/frontend.md) 展示了一个小切片，[情境验收](tests/scenarios.md) 列出可用来核对 Skill 行为的场景。

按路径读取或复制目录并不等于给宿主安装 Skill。若想让宿主自动发现，请依据该宿主的说明操作；这里不假定安装位置或流程。

## 可选：运行 Python 证据示例

在本目录下，用现有的 Python 3.10+ 运行（不需要安装第三方依赖）：

```console
python -B scripts/python_edges.py examples/python/after --before examples/python/before --forbid domain:infra
python -B -m unittest discover -s tests
```

Windows PowerShell 中，若已配置 `uv` 且装有合适的系统 Python，可将每条命令开头的 `python` 替换为 `& (uv python find --offline --system)`。

第一条命令输出 JSON。示例前后各有一条禁向依赖，但 `removed` 显示 `domain.service → infra.legacy` 被移除，`new` 显示 `domain.service → infra.replacement` 被新增：总数相同，边并不相同。退出 `0` 只表示扫描完成，不代表架构过关；还要核对发现、无法解析项、覆盖警告和行为证据。适用范围见 [Python 指南](references/python.md)。
