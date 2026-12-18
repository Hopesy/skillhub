# 项目配置与取材入口

## 项目配置与动态管理

项目数量随实际工作增减，统一维护在本地 `references/projects.json`（首次使用可从 `references/projects.example.json` 复制，或在看板「管理项目」弹窗中直接新增、停用或恢复；省略 `active` 的既有项目视为启用）。默认取材采用启用项目；历史报告继续识别全部项目。新项目名称自动成为会话关键词，项目目录用于关联本地会话。

示例配置结构见 [projects.example.json](projects.example.json)：

```json
[
  {
    "id": "alpha",
    "name": "示例项目甲",
    "short": "示例项目甲",
    "code": "ProjectAlpha",
    "color": "#277f74",
    "aliases": ["ProjectAlpha", "示例项目甲"],
    "roots": ["Desktop/ProjectAlpha"]
  }
]
```

- `roots` 支持绝对路径或相对用户主目录的路径（例如 `Desktop/ProjectAlpha`）。
- 优先取材入口通常包括各项目根目录下的 `README.md`、`AGENTS.md`、`docs/TODO.md`、`docs/exec-plans/`、`docs/validation/` 及近期 Git 提交与工作区变更。
- 报告默认保存目录为 `~/Documents/项目工作报告`，仅维护 `data/daily.md`（全部日报）、`data/week.md`（全部周报）、`工作报告看板.html` 和 `打开报告看板.cmd`。

## 阶段目标与术语规范维护

- **阶段重点**：本地维护在 `references/stage-priorities.json`（示例见 [stage-priorities.example.json](stage-priorities.example.json)）。每项包含确认日期、状态、启动条件及结束条件；生成计划前结合用户最新消息与验证记录复核，已有目标完成或方向调整后更新对应状态。
- **可选术语校验**：如团队对特定系统简称有全称约束（例如要求在正文和简报中将某缩写写作完整名称），可在本地新建 `references/term-rules.json`（格式见 [term-rules.example.json](term-rules.example.json)），保存与构建看板时自动校验。
- **会话目录与 worktree**：Git worktree 通过只读 Git 查询自动发现；迁移目录和公共聊天可通过取材命令的 `--project-map` 补充。同一项目可能包含多个持续使用的会话，按工作目录、项目别名与本期轮次筛选。

## 跨项目成果归属原则

- 多个项目联合交付的成果，按各自职责分别概括，核心实测指标集中放在主责项目下，避免跨项目重复堆砌。
- 独立维护的基础组件演进与发版归属对应组件项目，业务侧聚焦接入效果与终端体验。
- 历史报告中的测试数、准确率、耗时与交付版本是当时的记录；新一期均按本期最新证据与验证口径核对。
