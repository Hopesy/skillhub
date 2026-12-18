# 初始化文件内容参考

本文件提供 harness-run 的基础文件与可选专题模板，按项目缺口选取。先按 [project-setup.md](project-setup.md) 判断需要哪些文件；现有项目按 [existing-project.md](existing-project.md) 整合有效正文并清理旧体系，已接入项目增量维护。将 `{{PROJECT}}` 等项目字段按真实信息实例化；`{{YEAR}}` 和 `{{AUTHOR}}` 仅在项目许可已确定时填写。

模板不预置 Makefile 或业务脚本；实施时按实际项目需要建立构建、测试与验收入口。模板文件中的填写提示供复用，生成的项目说明不得残留占位。按下方文件名定位对应章节即可，无需每次通读。

协作指南通常写一次，当前计划、架构和同一任务 history 按重要变化维护。项目指令入口统一实例化为 AGENTS.md；额外的宿主转发文件和文档格式配置遵循 project-setup.md 中的接入约定。

---

## 根目录文件

### AGENTS.md

```markdown
# {{PROJECT}}

本文件是项目导航与运行入口；沿用当前活跃计划和已读上下文，按需读取：

- `docs/REPO_COLLAB_GUIDE.md`：首次接手或协作/文档红线变化时读。
- `docs/ARCHITECTURE.md`：模块边界与数据流；只读当前任务涉及部分。
- `docs/design/`：现行专题方案、业务规则与接口契约，按架构或计划链接读取。
- `docs/exec-plans/active/`：当前活跃计划（先读首屏 `## 接续摘要`）。
- `docs/exec-plans/bug-tracker.md`：真 Bug 全周期台账与已关闭回归索引。
- `docs/exec-plans/tech-debt-tracker.md`：非缺陷技术债与已知边界。
- `docs/histories/`：已交付变更与专题验收摘要。

## 运行与测试速查

- 启动：{{真实启动命令}}
- 测试：{{真实测试命令及隔离说明}}
- 数据红线：{{禁止测试写入正式数据目录等硬约束，无则简写}}

## 维护约定

复杂任务沿用一份精简活跃计划，首屏保留 `## 接续摘要`，已完成切片及时沉降到 `docs/histories/`；真 Bug 闭环记入 `bug-tracker.md` 并附回归测试。用户修正及时写回约束，长期规则维护在 `docs/design/` 或架构文档，高风险反转/否决注明 `superseded_by` 或 `status: rejected`。恢复上下文时核对最新约束、`HEAD` 与脏工作区范围；交付或交接前跑一次 `memory.py doctor`。
```

### README.md

````markdown
# {{PROJECT}}

## 简介

{{项目面向的用户、解决的问题和当前可用能力}}

## 快速开始

{{真实运行条件、安装/启动命令与最小使用示例；尚未实现的入口明确说明，首个切片后补实测结果}}

## 验证

{{真实测试命令、关键用户路径验收入口与必要环境条件}}

## 项目结构

{{当前源码和测试入口；不要根据模板猜测 apps/packages/infra 等不存在的目录}}

- `AGENTS.md`：协作导航，按需阅读。
- `docs/ARCHITECTURE.md`：模块边界和数据流。
- `docs/design/`：专题方案、业务规则和接口契约。
- `docs/exec-plans/`：活跃计划、缺陷台账与非缺陷技术债。
- `docs/histories/`：已交付变更摘要。

## 许可证

{{已有或已确定的许可证；未确定时省去本节}}
````

### CODEOWNERS

只有真实负责人已知时才实例化；保留已有规则，不能把示例团队写成项目负责人。

```text
* @example-org/example-team
```

### LICENSE

以下是保留的 MIT 模板，仅在项目已选择 MIT 时使用。已有许可证沿用，不能因模板默认值替换项目许可。

```text
MIT License

Copyright (c) {{YEAR}} {{AUTHOR}}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### .gitattributes

```text
* text=auto eol=lf

*.png binary
*.jpg binary
*.jpeg binary
*.gif binary
*.webp binary
*.pdf binary
```

### .gitignore

```text
# OS / Editor
.DS_Store
Thumbs.db
*.swp
*.swo
*~
.idea/
.vscode/
*.code-workspace

# Logs / temp
*.log
tmp/
temp/

# Env
.env
.env.*
!.env.example

# Node
node_modules/
.pnpm-store/
.yarn/
.turbo/
.next/
dist/
build/
coverage/

# Rust / Go / .NET
target/
bin/
obj/

# Python
__pycache__/
*.pyc
.venv/
*.egg-info/

# Terraform
.terraform/
*.tfstate
*.tfstate.*

# Cache
.cache/

# Machine-local AI agent hooks (embed local absolute paths; keep untracked)
.agents/hooks.json
.codex/hooks.json
.claude/settings.local.json
```

---

## docs/ 文件

### docs/REPO_COLLAB_GUIDE.md

```markdown
# 仓库协作约定

## 开发与验证

- 按用户目标、模块依赖和验收缺口选择工作，优先复用已有实现与成熟组件，保持简单、可运行的实现。
- 复用现有构建与测试；缺少关键验证时随实现补齐，检查真实输入输出。
- 涉及用户界面时，用可用浏览器、Computer Use 或领域工具验收真实路径；没有实际执行的检查明确标为未验证。
- 同类失败反复出现时调查环境、实现或约定，不能只重复同一尝试。

## 文档维护

- 文档以信息准确、简洁和便于接续为准；同一信息维护一处，其他位置链接。
- `AGENTS.md` 保持短导航与真实命令速查；本指南只在协作规则变化时更新。
- **活跃计划（`docs/exec-plans/active/`）**：首屏前 50 行固定保留 `## 接续摘要`（目标、最新约束、当前切片、已验 `HEAD`/脏范围、待验项、下一动作）；有限期目标完成后移至 `completed/`，长期滚动计划每验收完一个切片即沉降到 `docs/histories/` 并从活跃正文移除，保持精简（≤ 300 行 / 40 KB）。
- **缺陷台账（`docs/exec-plans/bug-tracker.md`）**：只记越过开发自测的真缺陷（行为已错），上半区管 `待修复`/`外部阻塞`/`已修待发`，下半区按 `### BUG-YYYYMMDD-slug` 沉淀根因与固化回归测试；发版后回扫关闭 `已修待发`；禁止用裸行 `status:`（改用 `- 状态：`）。
- **技术债（`docs/exec-plans/tech-debt-tracker.md`）**：仅记功能未坏的工程妥协、旧测试夹具与环境/样本限制。
- **专题与历史**：结构事实更新 `docs/ARCHITECTURE.md`，现行规则更新 `docs/design/`，交付结果归并至 `docs/histories/`（大文件按年/版本分卷，不移入 `docs/archive/`）。
- **单写者与退出门禁**：并行子代理/worktree 不直接写共享计划与台账，由主协调者核验后统一落盘；交付或交接前运行 `memory.py doctor` 检查链接、状态、计划体量与本机 hook 入库情况。

## 提交与配置

- 提交范围清晰，引用必要计划和验证结论；不为留记录而强行提交。
- 保留用户和其他执行者的改动，配置只改本任务相关部分；未经明确授权不自动合并主干、推送远端或执行外部发布。
- 启动依赖、环境变量名称和默认值在实际使用入口说明，不写入密钥或敏感日志。
```

### docs/ARCHITECTURE.md

```markdown
# 架构总览

{{当前产品用途与运行方式。未实现的部分明确标为拟定设计。}}

## 模块与依赖

| 模块 / 真实路径 | 职责与接口 | 依赖 | 当前状态 |
| --- | --- | --- | --- |
| {{模块}} | {{输入输出或公开契约}} | {{上游/下游}} | {{已实现/拟定}} |

## 关键数据流

{{从用户入口到处理、存储及输出的实际路径；必要时简述数据格式与持久化边界。}}

## 约束与重要取舍

{{兼容要求、依赖方向和关键设计理由；现行约定注明条件和来源，主题已有独立文档时链接该位置。}}

## 详细设计与来源

{{链接相关 docs/design/ 专题、真实源码入口和必要原始依据；保留用户指定的独立文档入口。}}

验证和推进状态见当前执行计划；本文件只在结构事实变化时更新。
```

### docs/exec-plans/bug-tracker.md

```markdown
# 缺陷台账

记录越过开发自测的真实缺陷（当前行为已错：报错、崩溃、错写、静默错漏、越权、明确性能退化或兼容故障）。新功能开发过程中的常规调试报错不入表；功能未坏的工程债放 `tech-debt-tracker.md`。

> 注意：为避免与决策状态机冲突，Bug 条目统一使用列表字段 `- 状态：...`，禁止在标题下写裸行 `status: open/fixed/closed`。

## 活跃缺陷（待修复 / 已修待发）

| 编号 | 状态 | 模块 | 现象与复现要点 | 下一步 / 关联版本 |
| --- | --- | --- | --- | --- |

## 已关闭修复记录

<!-- 每条保持 3–5 行、≤ 400 字以适配 memory.py recall 摘录；按时间倒序追加；超百条可按年分卷至 docs/histories/bug-fixes-YYYY.md。发版验收后回扫上方“已修待发”条目转入此处。

### BUG-YYYYMMDD-slug {#bug-YYYYMMDD-slug}
- 状态：已关闭（生效版本/环境） | 模块：<模块名>
- 现象与根因：<触发条件与根本原因>
- 修复与回归测试：<关键改动文件>；回归 `<测试路径/用例名>`
- 证据：<验证报告或提交链接>
-->
```

### docs/exec-plans/tech-debt-tracker.md

```markdown
# 技术债与已知边界

记录当前功能未坏、但需要长期跟踪的非缺陷工程债与已知边界（架构待重构、旧测试夹具过期、低版本/特殊环境未覆盖、账号权限或样本数据限制）。真 Bug 统一在 `bug-tracker.md` 跟踪。

| 日期 | 区域 | 债务或边界描述 | 为什么会存在 | 计划中的后续动作 |
| --- | --- | --- | --- | --- |
```

### 活跃计划参考结构（留在 skill 内按需实例化到 `docs/exec-plans/active/YYYY-MM-DD-<slug>.md`）

```markdown
# <目标的执行计划>

## 接续摘要

- 当前目标 / 切片：
- 最新用户约束及来源：
- 已验证版本或工作区变更范围 / 证据：
- 待验证项：
- 下一动作 / 重要阻塞：

## 目标与范围

- 用户要达成的结果：
- 包含 / 不包含：
- 必须保持的约束：

## 模块、依赖与风险

- 相关架构 / 代码入口：
- 推进顺序与关键依赖：
- 主要风险及处理方式（无则省略）：

## 里程碑与进度

使用可验收的用户能力作为里程碑。状态、验收结论和下一步只在重要检查点更新。
此处承载当前目标的 TODO；状态按证据填写待实施、已实现待验证、已验证或待核对，保留未完成要求和下一动作。

| 状态 | 用户能力 / 模块切片 | 前置依赖 | 验收条件与证据 |
| --- | --- | --- | --- |
| 待实施 | <具体能力> | <依赖或无> | <如何证明可用> |

## 验证入口

- 自动化检查：
- 必要的真实操作验收：
- 尚未验证的缺口：

## 重要决策（有变化时补充）

采用稳定章节 ID。状态和替代指针位于该章节首段；普通决定自然语言记录即可。以下为填写示例，实例化时替换为真实内容或删除。

### decision-id
status: accepted

- 结论、适用条件、依据（用户确认 / 实测 / 推断）：
- 现行主题位置：
- 旧决定改为 superseded，并在首段写 `superseded_by: 相对路径#现行ID`。
- 已否决方案使用 rejected，简述失败条件和原因。
```

### 变更历史参考结构（留在 skill 内按需实例化到 `docs/histories/YYYY-MM/YYYYMMDD-HHmm-<slug>.md` 或阶段交付记录）

```markdown
## [YYYY-MM-DD HH:mm] | Task: <简短任务名>

### Execution Context（仅保留确实可得且有用的字段）

- Agent ID:
- Base Model:
- Runtime:

### User Query

> <用户诉求的脱敏摘要>

### Changes Overview

- <主要变更与影响范围>

### Design Intent (Why)

<关键设计理由；已有计划可直接链接。>

### Validation

<被测代码版本或工作区变更范围、关键检查实际结论、待验证项和证据位置。>

### Files Modified

- <关键文件或计划链接，无需复制整个 diff 清单>
```

### docs/exec-plans/active/.gitkeep 和 docs/exec-plans/completed/.gitkeep

空文件，仅用于让 git 跟踪空目录。

---

## docs/design/ 专题文档

有实际内容或用户要求单独记录时创建。默认使用 `docs/design/<name>.md`，用户指定的名称和路径优先；已有有效专题整理时尽量复用正文，更新引用。按内容选择下列模板，短主题可只保留必要段落。

### docs/design/<name>.md（通用专题）

```markdown
# <专题名称>

## 当前结论与适用条件

<业务规则、接口约定或设计方案；拟定内容明确标注。>

## 依据与关键取舍

<用户要求、代码入口、测试或原始资料链接；需要追溯的旧决定注明状态和替代位置。>

## 相关实现与计划

<链接实现入口和当前计划；进度沿用计划维护。>
```

### docs/design/security.md（按需）

```markdown
# 安全默认约束

把安全默认值讲清楚，避免实现逐步演进时越走越散。

建议维护的内容：

- 认证与授权约束。
- 密钥和环境变量管理方式。
- 依赖治理与供应链安全要求。
- 数据分级、脱敏与保留策略。
- 对外 API、Webhook、文件上传和沙箱执行的规则。
```

### docs/design/reliability.md（按需）

```markdown
# 稳定性与可运维性

定义项目的运行质量底线。

建议维护的内容：

- 启动、健康检查和基本可用性要求。
- 日志、指标、链路的采集和访问约定。
- timeout、retry、backoff 的默认策略。
- 本地和 CI 的关键路径验证方式。
- 常见故障、排查路径和恢复步骤。
```

### docs/design/cicd.md（按需）

```markdown
# CI/CD 说明

定义本项目的构建、测试、发布流程。

建议维护的内容：

- 构建命令和产物。
- 测试分层（unit / integration / e2e）以及怎么跑。
- 发布渠道、版本策略、回滚路径。
- 远端 CI 的 job 列表和触发条件。
```

### docs/design/frontend.md（按需）

```markdown
# 前端协作说明

仓库里有前端界面时，把这份文档补完整。

建议在这里维护：

- 本地启动、构建和联调方式。
- 浏览器驱动的验收流程。
- 共享组件边界。
- 设计系统、样式变量和 CSS 规范。
- 前端测试策略。
```

### docs/design/product.md（按需）

```markdown
# 设计原则

沉淀产品层面相对稳定的设计原则。

建议维护：

- 整体交互目标、命令面或公共 API 边界。
- 关键用户路径或主流程。
- 复用与例外的判定标准。
```

专题从架构或计划中的相关位置链接；目录索引按数量与查找需要建立。已有文档按 [existing-project.md](existing-project.md) 整合到标准位置，更新引用并清理旧文件。
