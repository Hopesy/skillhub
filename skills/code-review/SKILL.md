---
name: code-review
description: "本地三端代理（Codex 默认 / Claude Code / Antigravity CLI agy）协同开发与审查闭环技能：支持查询本机代理配置（agents）、跨代理方案讨论（discuss）、结构化方案审查（plan）、主控自主委派开发（exec）及确定性代码验收（code）。主控可根据任务简繁、边界清晰度与各端实时配置，自主决定亲自实现或派发其他 Agent 协同开发，并完成异构验收；调用其他 Agent 过程中必须后台监控并随时汇报其进度。"
license: MIT
metadata:
  author: Hopesy
  version: "2.3.1"
---

# 本地多代理协同开发与审查闭环（Codex × Claude Code × Antigravity `agy`）

通过 [code_review.py](scripts/code_review.py) 将本机三个 CLI 代理整合成以当前主控为大脑的个人开发与验收协同层（均无需额外配置 API Key，直接复用本机登录态与实时配置）。派发前可用 `agents` 子命令毫秒级查看三端当前实际配置的默认模型与推理强度：

| 本地代理 (`--agent`) | 典型定位（实际模型以 `agents` 实时输出为准） | 常见协同分工 |
| :--- | :--- | :--- |
| **`codex`（默认）** | 高强度深层推理与严苛把关 | **首席审查与漏洞验收**（`plan` / `code`）、复杂并发/边界死角推演（`discuss`）及硬核模块攻坚（`exec`） |
| **`agy`（Antigravity CLI）** | 宏观架构与干净模块化编码 | **起草清爽架构方案**（`discuss`）、**按计划或指令编写低过度防御代码**（`exec`） |
| **`claude`（Claude Code）** | 灵活工程协同、长上下文与轻快执行 | **常规/大上下文开发委派**（`exec`）、跨视角方案对撞（`discuss`）或备选交叉审查（`plan` / `code`） |

详细审查红线见 [review-rubric.md](references/review-rubric.md)；完整子命令与 JSON 契约见 [cli-contract.md](references/cli-contract.md)。

---

## 全局硬性守则

1. **全流程与跨代理调用期间随时汇报进度（严禁静默干等）**：
   - **关键节点汇报**：启动方案讨论/起草、发起代理审查、委派 `exec` 开发或执行一次性批量修复、以及完成交付等每个节点，**必须随工具调用用 1–2 句话向用户简明同步当前动作、问题数与下一步**。
   - **调用其他 Agent 过程中随时监控汇报**：跨代理调用（`discuss` / `plan` / `exec` / `code`）通常耗时数十秒至十余分钟，**严禁同步长阻塞静默等待直至结束**。主 Agent 必须以异步/后台方式启动该命令并持续监控运行状态（直接读取 `.<项目名>-temp/code-review/` 下自动刷新的 `live-status-*.json` 心跳文件及工作区改动），在等待期间**随时向用户简明总结汇报被调 Agent 当前的实时进度**（已耗时、无输出空闲时长、最新动作及会话 ID），直至子代理执行完毕。
   - **双时钟防误杀超时机制**：`codex` / `claude` 流式后端默认采用 **`--idle-timeout 600`（连续 10 分钟无新输出才判假死）+ `--timeout 2400`（40 分钟兜底总墙钟，传 `0` 可仅启用空闲看门狗）**；`agy` 为单次 JSON 输出后端，仅启用 `--timeout`（不可传 `0`）。三端均具备交卷保护与超时诊断目录留存（`discuss`/`exec` 在已产出持久 `agent_session_id` 时支持 `--resume-id` 断点续跑；`plan`/`code` 超时返回审查 `session_id`，通过 `--session` 续跑）；调用时**不要随意把 `--timeout` 压短到 600s** 误杀活跃的 `xhigh` 深度推演。
2. **主控自主调度与模型配置**：
   - 未指定 `--agent` 时默认调用 **`codex`**；主控在跨代理派活前可先跑一次 `agents` 查看本机三端实时默认模型与可用状态，结合任务简繁与各端专长自由选择 `--agent codex|claude|agy`。
   - **默认沿用本地配置，按需微调**：未显式指定时默认不传 `--model` / `--effort`（避免盲猜不可用模型名导致报错）；主控可根据任务难易度按需传 `--effort` 调节推理强度，仅在用户点名或确知目标代理支持该模型名时传 `--model`。
3. **主控派发原则与异构验收底线（给授权、不写死规则）**：
   - **按需派发，避免为了派发而派发**：上下文已在手边、改几处即完的小改动由主控直接完成最快；当任务**边界清晰可独立交付**（如独立模块、整块测试补齐、专项重构、大范围检索，或需要另一端专长/长上下文/并行分担）时，主控可自主通过 `exec` 派发开发，并在指令中给足背景、目标文件、约束与验收命令。
   - **并行隔离与验收基准**：串行派发直接共享 `--repo`；若主控同时派发多个写任务（或预计会产生本地 commit），必须先记录主分支基准 SHA（如 `git rev-parse HEAD`），再建 `git worktree` 分别传入 `--repo` 隔离，合并后立即清理。无论代码由谁编写，主控均对最终合入、本地验证与交付质量负总责。
   - **异构验收与范围核对**：开发完成后尽量由与实现方不同的代理执行只读 `code` 验收（默认由 `codex` 验收；若某模块本身由 `codex` 实现，则由主控或 `agy`/`claude` 交叉复核），避免单模型自写自审的盲区。未提交改动留在主工作区时直接执行 `code`；若 worktree 分支已提交并合并回主分支（主工作区干净），必须传 `code --from <基准SHA>` 验收完整合并范围，避免默认对空工作区误判 `DELIVER_PASS`。
4. **默认 1 轮审查 + 一次性全部修复（按需最高 5 轮）**：
   - 默认 `--max-rounds 1`：单轮审查返回 `DELIVER_PASS`（0 问题）直接放行；返回 `BATCH_FIX_AND_DELIVER` 时，执行方必须在**单次批次内一次性修完所有有效问题并通过本地验证后直接交付**。
   - 用户明确要求多轮清零复审时传 `--max-rounds 2..5`，按 `BATCH_FIX_AND_RETRY` 循环复审直至 0 问题或满轮。
5. **反过度防御裁剪**：审查阶段的假想防御噪音已自动分流至 `suppressed_over_defensive_notes`（无需修改）；无论主控还是被委派代理编写/修复代码，都必须保持简洁模块化，禁止堆砌内部调用链冗余判空与吞错 `try/except`。
6. **静默无弹窗与过程目录**：统一调用本技能内的 `scripts/code_review.py`（自动定位当前技能目录，已封装 `CREATE_NO_WINDOW`、只读/写入沙箱隔离及超时进程树清理）；过程记录统一保存在 `.<项目名>-temp/code-review/`。

---

## 五大协同子命令与典型编排

运行需要 Python 3.11+。以下命令使用 `python3`；Windows 可替换为 `python` 或 `py -3`。macOS 的 `python3` 版本过低时，脚本会尝试切换到 Codex 自带的 Python，不修改系统设置。

以下 `<SKILL_DIR>` 指本 `SKILL.md` 所在目录（例如 `~/.gemini/config/skills/code-review`）。调用跨代理子命令（`discuss` / `plan` / `exec` / `code`）时，均须按守则 1 后台监控并随时向用户同步被调 Agent 的执行进展。

### 0. 查询本机代理与实时默认配置（`agents`，毫秒级纯本地读取）
主控在决定派发哪个 Agent 之前，可先快速查看三端可用性与当前实际配置的模型/强度：
```powershell
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" agents
```

### 1. 跨代理讨论或起草方案（`discuss`，只读不改文件）
当需要调用另一代理参与技术对撞，或委派某端起草精简方案时：
```powershell
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" discuss --repo <工作区> --agent <codex|claude|agy> -p "<讨论主题或需求>" [--out-file <方案保存路径>] [--resume-id <上轮agent_session_id>]
```

### 2. 结构化方案深度审查（`plan`，只读）
对非平凡改动，方案初稿就绪后可调用审查代理（默认 `codex`）核查契约冲突、遗漏边界与过度设计：
```powershell
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" plan --repo <工作区> --plan-file <方案路径> --goal "<原始需求与约束>" [--agent codex|claude|agy]
```
收到 `BATCH_FIX_AND_DELIVER` 后**一次性修订方案中所有有效问题**并定稿 TODO 清单。

### 3. 执行开发任务（主控直接实现，或自主 `exec` 委派实现）
- **主控直接实现**：小改动、上下文强耦合或需要快速闭环时，由当前主控直接模块化编码并跑通自检。
- **主控自主委派 `exec` 实现**：当任务边界清晰或适合借助其他代理的专长/速度/长上下文时，直接按计划文件（`--plan-file`）或内联任务指令（`-p`）派发给 `agy` / `claude` / `codex`（可按任务简繁可选传 `--effort`；并行多写任务时配合 `git worktree` 传不同 `--repo` 并在合入后立即清理）：
  ```powershell
  python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" exec --repo <工作区或worktree> --agent <agy|claude|codex> (--plan-file <定稿方案路径> | -p "<清晰的任务范围、约束与验收命令>") [-g "<补充约束>"] [--effort <level>]
  ```
  命令返回执行结束时工作区相对 `HEAD` 的待审变更快照 `changed_files`、执行报告与 `agent_session_id`（若已返回持久会话 ID，可带 `--resume-id` 追问续改；串行共享工作区需精确归属本轮修改或代理自行提交时，请对照派发前记录的基准或使用独立 `git worktree`）。

### 4. 代码修改与计划落实验收（`code`，只读）
编码与本地自检完成后，执行确定性 6 门过滤与只读漏洞验收（默认 `codex`，遵循异构验收原则；若改动已提交或刚合并并行 worktree 分支，务必传 `--from <基准SHA>` 覆盖完整范围）：
```powershell
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" code --repo <仓库目录> [--from <base>] [-c <sha>] [--plan-file <定稿方案路径>] -b "<任务目标>" [--agent codex|claude|agy]
```
- `DELIVER_PASS`（0 问题）：直接交付最终总结。
- `BATCH_FIX_AND_DELIVER`（默认单轮检出问题）：若用户明确要求“只读审查/不改代码”，直接报告 `findings` 与建议后交付，保持工作区原状；否则**一次性修复全部有效 `findings` 并跑通本地测试**，确认通过后交付最终总结（主控可直接修，也可再次用 `exec` 一次性传入修复清单委派修复）。

---

## 最终总结交付格式

向用户交付最终总结时，简明包含：
1. **协同与收敛概况**：各阶段参与的本地代理（`codex` / `claude` / `agy`）及生效模型、执行轮次与最终状态。
2. **核心修正清单**：方案与代码验收中抓出并一次性解决的关键漏洞或设计缺口（附源码文件点击链接），以及已过滤的过度防御噪音。
3. **验证证据与待决项**：本地构建/单测结果及任何需人工拍板的边界取舍。
