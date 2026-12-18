# write-project-reports

从本机 **Claude Code、Codex、Antigravity** 三端会话记录与项目代码/验证证据自动取材，生成结构化中文日报与周报，并同步构建带双栏阅读与项目管理的离线 HTML 报告看板。

## 核心能力

- **三来源无侵入会话取材**：通过 `scripts/collect_sessions.py` 按固定时间窗口（默认北京时间 17:00 截点，周末归入周一；周报为上周五 17:00 至本周五 17:00）扫描三端会话日志，自动识别 Git worktree 与会话内目录切换，支持分页读取、增量缓存与未归属候选排查。
- **双版本并列呈现（完整版 + 面向领导零黑话简报）**：
  - **日报**与**周报**均在同条 Markdown 记录内以 `<!-- brief:start --> ... <!-- brief:end -->` 分离完整正文与面向领导的零黑话简报；
  - 看板宽屏左侧展示完整报告、右侧并列展示简报，支持同项目悬停联动高亮、按项目筛选及**一键「复制简报」**（输出不含 Markdown 符号的编号纯文本，直接可粘贴至汇报群/邮件）。
- **事实核对、用户修正记忆与安全保存**：日报保存脚本 `save_daily_report.py` 校验日期唯一、每章节单项目单条、简报配对、事实/计划核对记录与源文件指纹防覆盖，持久保留用户措辞修正与取材检查点。
- **动态项目管理与看板热复用**：看板内置「管理项目」弹窗（由本机 `dashboard_service.py` 提供接口），支持新增、停用与恢复项目；`open_dashboard.py` 通过 `ego-browser` 复用已有看板标签页并核对内嵌数据哈希。

## 首次配置

技能默认开箱回退到 `references/projects.example.json`。首次使用建议按以下任一方式配置你自己的项目：

1. **在看板界面配置**：生成并打开看板后，点击右上角「管理项目」直接新增项目名称与本地根目录（自动生成本地 `references/projects.json`）。
2. **手动复制示例配置**：
   - 将 `references/projects.example.json` 复制为 `references/projects.json`，填入你的项目名称、标识、别名和目录；
   - 按需将 `references/stage-priorities.example.json` 复制为 `references/stage-priorities.json` 维护阶段重点；
   - 如需强制特定专有名词规范（例如要求缩写带全称），可将 `references/term-rules.example.json` 复制为 `references/term-rules.json`。

> 本地配置文件 `references/projects.json`、`references/stage-priorities.json`、`references/term-rules.json` 已加入 `.gitignore`，不会误提交至仓库。

## 典型用法

```text
/write-project-reports 写今天的日报
/write-project-reports 周报，从上周五到今天下午
/write-project-reports 补齐本周二和周三的日报
/write-project-reports 刷新看板
```

## 参考文档

- [技能执行协议](SKILL.md)
- [项目配置与取材入口](references/projects.md)
- [日报、周报与简报格式规范](references/report-formats.md)
- [事实、计划与用户修正核对](references/report-quality.md)
- [三来源会话取材流程](references/conversation-sources.md)
- [本地 HTML 看板与复用流程](references/dashboard.md)

## 运行测试

在仓库根目录执行：

```bash
python -B -X utf8 -m unittest discover -s skills/write-project-reports/scripts -p "test_*.py" -v
```
