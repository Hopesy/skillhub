# 事实、计划与用户修正

## 内容选择

日报在“今日”“明天”各章节内每个项目只写一条，通常 1—2 句话。同项目的多项成果先归纳、再写成一个段落，围绕业务结果选择代表性数字，合并相关行动并保留必要条件；详细步骤和重复日志留在项目资料。补充进展与状态时更新该项目已有条目，用户要求保留的细节在条目内展开。

先核实详细留痕／完整周报，再提炼简报：日报与周报简报均面向领导汇报，日报每项目一句短话（约 20—45 字），周报每项目 1—2 句（约 45—100 字）且**必须均衡覆盖「新增功能」「关键缺陷修复」「性能与质量提升」**三类领导最关心的成果，保留影响结论的阶段与条件；禁止带入内部阶段／批次代号、工具与审查流水、代码提交／分支动作、工程实现黑话（容器、镜像、内核重构、流式推送、外置存储、缓存、留出集、热修、盲测、回归、运行锁）、内部包名及错误码，技术细项和验证流水留在左侧完整版。简报与正文采用同一周期、取材窗口、项目和最新状态；修改正文时同步复核对应简报，简报的用户修正独立保存。格式见 [简报](report-formats.md#简报)。

同一事项按“项目＋业务对象＋目标”确定稳定 ID，例如 `ProjectAlpha:export:validation`。跨会话、跨 Agent 和跨天的阶段推进使用相同 ID，依据最新验证更新状态。日报突出本窗口新增进展；周报归纳本周最终状态及有用的阶段成果。

区分事实发生时间 `occurredAt`、消息或文档记录时间 `recordedAt`、最近确认时间 `confirmedAt`，均使用带时区的 ISO 时间。当天消息中引用旧成果时回溯实际发生时间。数值比较采用相同样本和统计口径；跨轮测试数按测试范围核对后表达。

## 上一份计划与后续安排

用 `report_memory.py` 读取上一份日报，逐项记录 `completed`、`continuing`、`changed`、`blocked`，附当前证据；首次生成记 `first_report`，上一份无明确计划记 `no_plan`。已完成事项结束延续，方向调整采用最新决定。正文保留对阅读有用的变化。

后续安排依据顺序：用户最新指定 → 已确认下一步 → 遗留事项 → 经复核的阶段目标。每条写清行动和预期结果，必要时带启动条件。资料中暂缺明确安排时使用“暂无已确认安排。”。阶段目标使用前检查 `stage-priorities.json` 的确认日期、状态、启动条件和结束条件；完成、调整或新证据出现后更新对应记录。

## 核对记录

完整生成日报时，在临时工作目录写 JSON，保存时通过 `--review-file` 传入。下面展示字段；项目和时间替换为本期事实。`text` 必须与最终日报对应事项正文一致；每条今日／明天事项都有对应条目。一个概括事项可列出多个来源，关键数值各带验证范围。

```json
{
  "reportDate": "2026-11-02",
  "sourceWindow": {"startInclusive": "2026-10-30T17:00:00+08:00", "endExclusive": "2026-11-02T17:00:00+08:00"},
  "facts": [{
    "id": "ProjectAlpha:sample-batch:validation",
    "project": "ProjectAlpha",
    "text": "完成本批样本验证，整理误检及兼容问题。",
    "status": "verified",
    "occurredAt": "2026-11-02T16:00:00+08:00",
    "recordedAt": "2026-11-02T16:10:00+08:00",
    "confirmedAt": "2026-11-02T16:20:00+08:00",
    "evidence": [{"reference": "实际日志路径:行号／会话 ID:消息 ID／验证文件路径"}],
    "metrics": [{"scope": "本批实际样本范围", "reference": "实际验证记录位置"}]
  }],
  "plans": [{
    "project": "ProjectAlpha",
    "text": "复核误检样本并完成同批回归。",
    "basis": "confirmed_next_step",
    "reference": "已确认下一步的实际消息位置",
    "expectedResult": "形成修正后的同批回归结果",
    "condition": "必要条件"
  }],
  "previousPlanReview": [{"project": "ProjectAlpha", "plan": "上一份计划原文", "status": "continuing", "reference": "当前进展来源"}],
  "candidateDecisions": [{"path": "候选日志实际路径", "line": 1, "decision": "irrelevant", "reason": "根据实际正文说明归属或重复关系"}],
  "briefReview": [{"section": "今日", "project": "ProjectAlpha", "text": "完成复杂样本质量验证。", "reference": "对应成果 ID 或实际来源位置；已核对成果阶段"}]
}
```

成果状态使用 `in_progress`、`implemented`、`verified`、`deployed`、`accepted`、`blocked`。计划依据使用 `user`、`confirmed_next_step`、`carryover`、`stage_goal`；阶段目标附 `stageReviewedAt`。项目外候选记录逐项确认后标记 `included`、`irrelevant` 或 `duplicate`；纳入候选时补充映射并重新扫描，或在证据中保留其完整读取和来源依据。

## 用户修正与保存方式

读取 `report_memory.py` 返回的当天完整报告、上一份报告和 `userEdits`，取得 `baseSha` 后起草。单项目补充采用 `merge`，每个提交的项目章节替换该章节中的对应项目，其他项目保持。完整重写采用 `replace`，移除已有项目章节须依据用户明确要求指定 `--remove-project`。

用户主动删减、改写或修正状态时，用 `--user-edit` 写明用户要求。程序保留修改前后内容及确认时间，后续生成读取这些记录。自动恢复原样回流的旧内容；对于换了表达方式的同一事实，结合最新证据和用户要求进行语义核对。新证据涉及用户已修正事项时写清阶段变化。

保存前校验标题、日期、空内容、项目前缀、每章节每项目单条、项目遗漏、源文件指纹、事实与计划覆盖，以及简报格式与项目对应。保存后核对 HTML 内嵌两版与 Markdown 一致，再记录检查点。回退副本保存在状态目录，交付目录保持简洁。
