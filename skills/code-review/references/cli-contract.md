# `code_review.py` CLI 契约与多代理映射说明

脚本位于技能目录 `scripts/code_review.py`。以下使用 `python3`（Python 3.11+）；Windows 可改用 `python` 或 `py -3`。macOS 默认 Python 过旧时，入口会尝试使用 Codex 自带运行时。

## 1. 三端本地代理与权限映射（`--agent`）

| `--agent` 取值 | 本机可执行文件自动定位 | 只读模式（`plan` / `code` / `discuss`） | 写入执行模式（`exec`） | 默认配置来源（未传 `--model`/`--effort` 时） |
| :--- | :--- | :--- | :--- | :--- |
| **`codex`（默认）** | `@openai/codex-win32-*/.../codex.exe` | `codex exec -s read-only --json` | `codex exec -s <auto> --json`（`--sandbox auto` 在本机配置 `danger-full-access` 时沿用以避免 Windows 沙盒 `spawn EPERM` 循环，否则 `workspace-write`） | `~/.codex/config.toml` |
| **`claude`** | `@anthropic-ai/claude-code/bin/claude.exe` | `claude -p --output-format stream-json --verbose --tools Read,Glob,Grep,Bash --disallowedTools Edit,Write,NotebookEdit` | `claude -p --output-format stream-json --verbose --permission-mode acceptEdits` | `~/.claude/settings.json` |
| **`agy`** | `%LOCALAPPDATA%/agy/bin/agy.exe` 或 `~/.gemini/bin/agy.exe`（Windows 下若未设代理环境变量自动检测系统 `Internet Settings` 代理） | `agy --mode plan --sandbox --print-timeout 0 -p=...` | `agy --mode accept-edits --dangerously-skip-permissions --print-timeout 0 -p=...` | `~/.gemini/antigravity-cli/settings.json` |

---

## 2. 七大子命令速查

```powershell
# 0) 查询本机三端代理可用性与实时默认模型/强度（纯本地读取，不调用模型）
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" agents

# 1) 确定性 6 门文件筛选预览（不调用模型）
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" preview --repo . [--from main] [-c <sha>]

# 2) 讨论或起草方案（只读，支持 --resume-id 多轮追问、--out-file 保存方案初稿）
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" discuss --repo . --agent <codex|claude|agy> -p "<主题>" [--out-file <plan.md>] [--resume-id <id>]

# 3) 结构化方案审查（只读，默认 codex 1 轮，最高 5 轮）
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" plan --repo . --plan-file <plan.md> --goal "<需求>" [--agent codex|claude|agy] [--max-rounds 1]

# 4) 委派执行开发任务（允许工作区写入，支持 --plan-file 或内联 -p，返回执行结束时的工作区待审变更快照 changed_files）
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" exec --repo <工作区或worktree> --agent <agy|claude|codex> (--plan-file <plan.md> | -p "<任务与验收约束>") [-g "<补充约束>"] [--effort <level>] [--resume-id <id>]

# 5) 结构化代码与计划落实验收（只读，默认 codex 1 轮，最高 5 轮；已提交或合并并行 worktree 后须传 --from <基准SHA>）
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" code --repo . [--from <基准SHA或分支>] [-c <sha>] [--plan-file <plan.md>] -b "<背景>" [--agent codex|claude|agy] [--max-rounds 1]

# 6) 导出审查会话总结
python3 -B -X utf8 "<SKILL_DIR>/scripts/code_review.py" summary --repo . --session <session_id> [-f markdown|json]
```

---

## 3. 审查门禁动作（`gate_action`）

- **`DELIVER_PASS`**：`issue_count == 0`，直接进入下一阶段或交付总结。
- **`BATCH_FIX_AND_DELIVER`**：默认单轮模式（`max_rounds == 1`）检出问题 → 一次性全部修复并通过本地验证后直接交付。
- **`BATCH_FIX_AND_RETRY`**：多轮模式（`max_rounds > 1`）未满轮 → 一次性全部修复后带 `--session <session_id>` 继续下一轮。
- **`DELIVER_AT_MAX_ROUNDS`**：多轮模式达到轮次上限仍有未决项 → 停止循环并交付遗留清单。

---

## 4. 双时钟超时、心跳观测与断点续跑

- **`--idle-timeout <秒>`**（默认 `600`，`0` 禁用）：适用于流式后端（`codex --json` / `claude stream-json`），每有新输出或产物写入即自动续期；仅当连续无新输出达到阈值时判 `idle_timeout` 终止。
- **`--timeout <秒>`**（默认 `2400`）：兜底总墙钟上限。流式后端传 `0` 可仅依赖 `--idle-timeout`；`agy` 采用单次 JSON 输出，**仅启用 `--timeout` 总墙钟（不接受 `--timeout 0`）**。若同时显式传入较短 `--timeout`，流式后端生效空闲阈值自动收敛至 `min(idle_timeout, timeout)`。
- **交卷保护与诊断留存**：触发超时前与 3s 收尾宽限结束后均会完整核验三端交卷证据（Codex 要求 `turn.completed` + 非空 `-o` 输出；Claude 要求最终 `type=result`；AGY 要求完整非错 JSON 信封）；确认超时后保留 `timeout-*/`（含 `timeout-diag.json` 及各非空 `<agent>.stdout.log` / `<agent>.stderr.log` / 输出产物，单文件复制失败不影响核心诊断落盘）。错误 JSON 返回 `timeout_kind`、`elapsed_sec`、`idle_sec`、`diag_dir` 及对应恢复标识：`discuss`/`exec` 在已获得持久 `agent_session_id` 时可带 `--resume-id` 续跑（`agy` 为单次缓冲 JSON 输出，若首次运行尚未产出信封即超时则无 `agent_session_id`，需重新发起）；`plan`/`code` 超时返回审查 `session_id`，直接带 `--session <session_id>` 续跑。
- **工作区快照与归属说明**：`exec` 返回的 `changed_files` 是执行结束时当前工作区相对 `HEAD` 的待审变更快照（串行共享工作区时包含已有未提交修改，且不含代理已提交的改动）；需要精确归属本轮改动或合并并行 `git worktree` 后验收，应记录派发前基准 SHA 并用 `code --from <基准SHA>` 核对完整范围。
- **实时心跳文件**：运行期间按每次调用唯一标识原子刷新 `live-status-<task>-<run_tag>-<pid>.json`，并发同进程运行互不覆盖，结束后自动清理。
