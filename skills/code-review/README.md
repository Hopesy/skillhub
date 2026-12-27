# code-review

驱动本地三端 CLI 代理（**Codex** 默认、**Claude Code**、**Antigravity CLI `agy`**）按实时配置与各自专长协同开发与验收：支持查询本机代理配置（`agents`）、方案讨论起草（`discuss`）、结构化方案审查（`plan`）、主控自主委派开发（`exec`）及确定性代码漏洞验收（`code`）。无需额外配置 API Key，直接复用本机已有登录态与默认模型配置；在调用其他 Agent 过程中由主 Agent 全程后台监控并随时汇总汇报进度。

## Python 运行环境

`code-review` 依赖 Python 3.11+ 的标准库 `tomllib`。在仓库根目录运行 `python3 -B -X utf8 skills/code-review/scripts/code_review.py agents` 可检查本机代理配置，不会调用模型。Windows 可将 `python3` 换成 `python` 或 `py -3`。

如果 macOS 的 `python3` 是旧版本，CLI 会尝试使用 `~/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3`。没有可用的内置运行时，请直接用 Python 3.11+ 启动脚本。无需替换系统 Python。

## 典型用法

### 1. 主控作为开发总控（按任务简繁自主决策 + 异构验收）

```text
使用 code-review 完成本次需求：
先按需查看本机 agents 配置，自行判断哪些部分直接实现、哪些独立子任务适合委派其他代理通过 exec 完成，最后做只读代码验收并一次性修完问题交付。
```

仅只读审查（不修改工作区，只输出审查结论与问题清单）：

```text
使用 code-review 只读审查当前未提交改动（或对比 main 分支），只输出问题清单与修复建议，不要修改工作区文件。
```

审查并一次性修复验证：

```text
使用 code-review 审查当前未提交改动（或对比 main 分支），把审出来的问题一次性全部修复并通过测试。
```

### 2. 跨端分工（如在 Codex 中委派 `agy` / `claude` 出方案与编码）

输入 `$code-review`，将方案起草与编码委派给 `agy` 或 `claude`，由 Codex 专注深审把关：

```text
使用 $code-review 协同完成本次改造：
先通过 --agent agy 讨论起草精简方案，审查修订后用 exec --agent agy 执行 TODO 实现，最后完成代码漏洞验收。
```

### 3. 查看本机代理配置、微调强度或开启多轮清零复审

- **查看三端实时配置**：运行 `code_review.py agents` 即可查看本机 `codex` / `claude` / `agy` 当前生效的默认模型、推理强度与可用性。
- **切换代理与按需微调强度**：默认不传 `--agent` 即调用 `codex`，主控可按任务特性切换 `--agent claude` 或 `--agent agy`，并在需要时按难易度传 `--effort`；未指定模型时直接沿用目标代理本地默认配置。
- **审查轮次策略**：默认 **1 轮深度审查（`--max-rounds 1`）+ 一次性全量修复验证交付**；对高风险模块可要求“开启最多 3–5 轮复审直至 0 问题”（`--max-rounds 2..5`）。
- **跨代理进度随时同步**：调用其他 Agent 期间主 Agent 以异步/后台方式持续监控子代理运行状态与过程日志，随时向用户简明汇报被调 Agent 的进展，避免长时间黑盒等待。

## 核心工程机制

- **前置确定性 6 门过滤**：基于 `git diff --raw -z` 与 `--literal-pathspecs` 采集暂存、未暂存与未跟踪文件，自动硬隔离 `.env`/密钥文件、符号链接越界读取、`.*-temp` 过程目录、锁文件与构建产物。
- **物理只读隔离与无窗口调度**：审查与讨论阶段强制锁定只读沙箱（`codex -s read-only` / `claude` 只读工具白名单 / `agy --mode plan --sandbox`），直连原生 `.exe` 配合 `CREATE_NO_WINDOW` 与超时进程树回收，零终端弹窗。
- **反过度防御分流 + 滑窗行号重定位**：通过独立 `suppressed_over_defensive_notes` 字段隔离内部调用链冗余判空与吞错兜底冲动，保留连续整行精确匹配修正偏移行号。

## 参考

- [技能执行协议](SKILL.md)
- [双模型分工与反过度防御红线](references/review-rubric.md)
- [CLI 子命令与 JSON 契约](references/cli-contract.md)

回归测试直接导入模块，不经过 CLI 的自动切换。请在仓库根目录用 Python 3.11+ 执行（将 `python3` 替换成实际解释器路径）：

```bash
python3 -B -X utf8 -m unittest discover -s skills/code-review/scripts -p "test_*.py" -v
```
