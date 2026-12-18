# 会话取材流程

生成或重新汇总日报、周报时读取本参考。默认**同时读取报告时间段内 Claude Code、Codex 与 Antigravity 的相关项目聊天**，从中提取实际工作、用户决策和验证结果，再与项目记录组成报告依据。

## 0 三来源索引与读取

脚本支持的本机默认会话位置（相对用户主目录 `~`）：

| 来源 | 入口 | 读取方式 |
| --- | --- | --- |
| Claude Code | `~/.claude/projects` | 递归读取项目的 JSONL 会话，按记录中的 cwd、sessionId 和 timestamp 关联 |
| Codex | `~/.codex/sessions`、`~/.codex/archived_sessions`（或内置线程工具） | 逐消息日期筛选，支持 JSONL 和 JSONL.ZST |
| Antigravity | `~/.gemini/antigravity/brain`、`conversation_summaries.db` | 优先读取 `transcript_full.jsonl`（回退 `transcript.jsonl`），从只读 SQLite 关联 `workspace_uris` 与父子会话 |

Claude Code、Codex 与 Antigravity 分别检查，直到三类来源都完成本期覆盖核对。所有取材操作严格只读，原始会话留在原目录。

### 默认固定窗口

日报以北京时间 17:00 为截止：周二至周五覆盖前一天 17:00 至当天 17:00；周一覆盖上周五 17:00 至周一 17:00，周末累计到周一。补报按缺失工作日分别生成，当天 17:00 前默认补到最近完整周期。周报覆盖上周五 17:00 至本周五 17:00（满七天），与本周五份日报的统计范围无缝对应。时间区间采用左闭右开。

先列出缺失日报日期或周报周期，再用 `scan --start <带时区时间戳> --end <带时区时间戳>` 显式扫描：

```powershell
python -B -X utf8 '<技能目录>/scripts/collect_sessions.py' scan --start '2026-11-06T17:00:00+08:00' --end '2026-11-09T17:00:00+08:00' --output '<临时目录>/report-sessions.json'
```

同一大区间一次完整读取后可按消息时间切分逐日或按周归纳，保留原始来源、哈希和阅读状态，逐期记录候选归属及事实依据。

### 连续检查点机制（按需用于连续取材）

需要从上次日报检查点连续接续时可执行：

```powershell
python -B -X utf8 '<技能目录>/scripts/collect_sessions.py' scan --daily-root '<报告根目录>' --output '<临时目录>/daily-sessions.json'
```

查看下次默认起点：

```powershell
python -B -X utf8 '<技能目录>/scripts/report_checkpoint.py' --root '<报告根目录>'
```

- 有持久检查点时，从 `coveredThroughExclusive` 开始，含该时刻；扫描截止采用本次索引的快照时间，左闭右开连续衔接。
- 完成三来源阅读、覆盖核对并形成完整日报后，保存脚本在日报成功保存后推进检查点；取材中断、来源读取异常、只改措辞或单个项目时沿用原检查点。
- 持久检查点位于 `~/.codex/state/project-reports/`，按报告根目录区分；临时索引写入 `~/.codex/tmp/project-report-sources/`。

### 参数说明与缓存状态

- `--start` 支持日期或 ISO 时间戳，日期从当日 00:00 起；`--end` 的日期包含当天，时间戳作为右侧开区间截止值，省略时采用当前时间。无时区值采用 Asia/Shanghai。
- 项目名称、基础目录和启用状态读取 `references/projects.json`（缺失时回退 `projects.example.json`），自动用只读 Git 命令发现 worktree。迁移目录或公共会话可通过 `--project-map` 传入 JSON：`{"roots":{"ProjectAlpha":["/path/to/extra-root"]},"sessionProjects":{"codex:<session-id>":"ProjectAlpha"}}`。
- 项目外消息提及项目标识时进入 `unmatchedCandidates`，结合正文确认后补映射或记录排除／去重理由。
- 读取 `.jsonl.zst` 压缩归档需要 Python 3.14 或更新版本（内置 `compression.zstd`）。
- 扫描缓存位于 `~/.codex/state/project-reports/session-cache`，文件变化时自动重新解析；需要完整重建时传 `--no-cache`。
- 逐项目／来源输出 `read_complete`、`verified_zero`、`awaiting_read`、`needs_mapping`、`source_unavailable`、`read_error`。

### 分页读取正文

先列出候选会话，再使用返回的精确 `key`：

```powershell
python -B -X utf8 '<技能目录>/scripts/collect_sessions.py' list --index '<临时目录>/report-sessions.json' --agent claude-code --project ProjectAlpha

python -B -X utf8 '<技能目录>/scripts/collect_sessions.py' read --index '<临时目录>/report-sessions.json' --session '<上一步返回的 key>' --offset 0 --limit 10 --max-chars 2500
```

`--agent codex` 对应 Codex，`--agent antigravity` 对应 Antigravity。按 `nextOffset` 继续读取；`truncated: true` 时缩小 `limit` 并设置 `--max-chars 0` 获取完整消息。脚本保留用户文本和助手公开回复，自动略过工具原始输出、思考推理、系统元消息与压缩摘要，并合并同源事件与归档副本中的重复消息。

## 整理事实与成稿前核对

1. 优先采用用户最新明确修正；历史会话按事实发生顺序归纳，结合最新有效验证结果确定截止时的实际状态。
2. 对测试数量、样本准确率、耗时和版本状态，沿会话中的路径回查对应项目验证文档或 Git 记录。
3. Claude Code、Codex、Antigravity 及协作子会话引用同一交付物或同一轮验证时按一个成果归并。
4. 成稿前逐项目确认三来源的覆盖状态、未归属候选判定、量化结论口径及用户最新优先级。
