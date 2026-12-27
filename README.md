# SkillHub (`Hopesy/skillhub`)

面向实战工程闭环的 AI Agent 技能包集合，兼容 [Skills.sh](https://skills.sh) 生态，支持 **Claude Code、Codex、Antigravity（桌面端 & `agy` CLI）、Cursor、Windsurf、Gemini CLI** 等主流开发代理。

---

## 快速安装

```bash
# 交互式选择技能与目标 Agent 安装
npx skills add Hopesy/skillhub

# 查看仓库内所有可用技能
npx skills add Hopesy/skillhub --list

# 安装单个指定技能（例如安装到全局）
npx skills add Hopesy/skillhub --skill harness-run -g
npx skills add Hopesy/skillhub --skill code-review -g
npx skills add Hopesy/skillhub --skill write-project-reports -g

# 指定安装到特定 Agent（如 claude-code / codex）
npx skills add Hopesy/skillhub --skill revit-api -a claude-code

# 卸载已安装技能
npx skills remove
```

---

## 技能总览与选型速查

| 分类 | 技能 | 一句话定位 | 主要运行依赖 |
| :--- | :--- | :--- | :--- |
| **研发与协同** | [harness-run](skills/harness-run/) | 新老项目标准化接入、跨会话可追溯记忆留存与“编码→测试→真实验收”自主推进 | Python 3、Git |
| **研发与协同** | [code-review](skills/code-review/) | 本地三端代理（Codex / Claude Code / `agy`）协同开发与验收：查实时配置（`agents`）、讨论起草、确定性 6 门过滤审查、主控自主派发开发（`exec`）与异构漏洞验收 | Python 3.11+（macOS 可自动使用 Codex 自带运行时）、Git、本机 `codex` / `claude` / `agy` |
| **研发与协同** | [write-project-reports](skills/write-project-reports/) | 从 Claude Code / Codex / Antigravity 三端会话与项目记录自动生成中文日报与周报，内置双栏「完整版 + 零黑话可复制简报」离线 HTML 看板与动态项目管理 | Python 3（读取 `.zst` 归档需 3.14+）、Git、可选 `ego-browser` |
| **Revit 开发** | [saury-revit](skills/saury-revit/) | 基于 `Saury.Revit.Template` 交互式创建 Revit 2026 插件工程（MVVM + DI）并按规范扩展功能 | .NET 8.0+ SDK、Revit 2026 |
| **Revit 开发** | [revit-api](skills/revit-api/) | 基于 `RevitAPI.dll v26.0.4.0` 的离线精准 API 查询库（30 个命名空间 / 2,724 个类型 + 11 套核心模式） | Python 3 |
| **Revit 开发** | [revit-automate-test](skills/revit-automate-test/) | Revit 插件真机验收：程序集预加载冒烟、`.addin`/MSI 部署核验、UI Automation 驱动 WPF 与 Journal 取证 | Windows PowerShell、Revit 真机环境 |
| **文档与发布** | [pdf-patch](skills/pdf-patch/) | 无文本层的扫描件/图片型 PDF 局部文字无痕修补（底色噪点采样、多字体对比匹配、基线灰度对齐与截图核验） | Python 3、PyMuPDF、Pillow |
| **文档与发布** | [typos](skills/typos/) | 通过一个 Skill 管理文章、日常、瞬间、评论和首页，查看访问统计与密钥权限，保留 Markdown 与图床工作流 | Node.js 22+、Typos API 密钥，上传本地图片时另配图床 |

> **常用组合推荐**
> - **日常全栈/长程软件研发**：`harness-run`（管架构文档、执行计划与跨会话记忆） + `code-review`（让擅长清爽编码的模型写实现，调用深层推理模型只读抓漏洞并一次性修完）。
> - **Revit 插件从零开发到交付**：`saury-revit`（初始化 MVVM+DI 工程） → `revit-api`（查准 2026 真实 API 签名写业务） → `revit-automate-test`（拉起 Revit 真机跑 WPF UI 自动化与 Journal 验收）。

---

## 各技能详细用途与触发方式

### 一、通用研发工程与多代理协同

#### 1. [`harness-run`](skills/harness-run/) — 项目持续开发与跨会话记忆框架
- **解决什么问题**：中大型或跨多天开发的项目容易出现文档散乱、上下文压缩后遗忘用户约束、以及 Agent 只写完代码就停手而未做真实端到端验收。
- **核心能力**：
  - **新老项目统一收拢**：新建项目自动搭建精简骨架；存量项目自动将散落旧资料整合进标准目录（`AGENTS.md` 短导航与命令速查、`docs/ARCHITECTURE.md`、`docs/design/` 专题、`docs/exec-plans/` 活跃计划/缺陷全周期台账/技术债与 `docs/histories/` 交付归档）并清理冗余旧件。
  - **跨会话记忆接续与机械体检**：自动为 Claude Code / Codex / Antigravity 注册项目级 Hook（支持关联 Git Worktree 与活跃计划自动发现），通过层级加权 `memory.py recall` 按需召回现行约束与已否决方案，交付前运行 `memory.py doctor` 机械核验链接、决策状态、活跃计划体量、缺陷回归索引与本机 Hook 未入库。
  - **真实证据验收与防死循环护栏**：围绕用户路径逐个切片推进编译、运行与真实交互验证，内置同因失败熔断、脏工作区基线与 5 项退出门禁，拒绝仅凭静态阅读宣布完成。
- **常用调用示例**：
  - `使用 harness-run 接入当前项目，整理现有文档并跑通构建测试基线。`
  - `使用 harness-run 接续当前项目的活跃计划，继续完成下一个待验收切片。`

#### 2. [`code-review`](skills/code-review/) — 本地多代理协同开发与确定性审查闭环
- **解决什么问题**：单一模型既做设计又写代码容易产生盲区（如宏观编码模型偶漏极端并发/边界条件，而高强度推理模型直接下场改码又容易写出层层判空的过度防御样板代码）；同时让当前主控能够按任务简繁与各端实时配置自主派发开发，免去手动切终端与复杂 API Key 配置。
- **核心能力**：
  - **三端本地 CLI 零配置互通 + 实时配置感知与监控汇报**：提供 `agents` 毫秒级查看本机 `codex` / `claude` / `agy` 可用性与实时默认模型/强度；支持双时钟防误杀超时与 `live-status-*.json` 心跳观测，调用期间主 Agent 后台监控并随时汇报实时进度。
  - **覆盖研发全流程五类动作**：支持 `agents`（查本机配置）、`discuss`（跨代理只读讨论/起草方案）、`plan`（结构化方案审查）、`exec`（主控自主按计划文件或内联 `-p` 委派开发，支持按需 `--effort` 与并行 `git worktree` 隔离）、`code`（只读代码改动与需求落实验收）。
  - **确定性护栏 + 反过度防御**：前置 6 门过滤自动剔除二进制、`.env` 等密钥路径、符号链接越界读取与构建噪音；后置滑动窗口精确修正漂移行号，并通过独立 `suppressed_over_defensive_notes` 分流槽拦截冗余判空和吞错兜底建议。默认 **1 轮深审 + 一次性全量修复交付**（支持纯只读输出或按需开启最高 5 轮清零复审）。
- **常用调用示例**：
  - `用 code-review 推进本次需求：先看下本机 agents 配置，自行判断直接写还是用 exec 委派子任务，最后做异构只读代码验收并一次性修完问题。`
  - `用 code-review 只读审查当前未提交改动（或对比 main 分支），只输出问题清单与建议，不修改工作区。`

#### 3. [`write-project-reports`](skills/write-project-reports/) — 三端会话取材的中文日报周报与双栏离线看板
- **解决什么问题**：跨多个项目并行使用 Claude Code、Codex 和 Antigravity 开发时，写日报/周报容易漏掉细节、混淆阶段状态，且研发留痕版与面向领导汇报的大白话版本难以兼顾。
- **核心能力**：
  - **三来源固定窗口取材**：按北京时间 17:00 截点（周末归周一、周报上周五至本周五）只读扫描三端会话日志，自动识别 Git worktree 与目录切换，支持分页读取、增量缓存与未归属候选核对。
  - **双栏呈现 + 零黑话一键复制**：日报与周报均在同一份 Markdown 内维护左侧完整正文与右侧面向领导的零黑话简报，看板并列展示并支持同项目悬停联动、按项目筛选与一键复制无 Markdown 符号的汇报纯文本。
  - **事实校验、记忆保留与动态项目管理**：内置源文件指纹防覆盖、用户措辞修正持久化、阶段重点跟踪，以及看板内直接新增/停用/恢复项目（本地私有配置与术语规则自动 `.gitignore` 隔离）。
- **常用调用示例**：
  - `/write-project-reports 写今天的日报`
  - `/write-project-reports 周报，从上周五到今天下午`

---

### 二、BIM / Autodesk Revit 二次开发套件

#### 4. [`saury-revit`](skills/saury-revit/) — Revit 2026 插件工程脚手架与扩展器
- **解决什么问题**：手动新建 Revit 插件容易配错 `.csproj` 框架目标、`.addin` GUID、Host 依赖注入容器或 `Debug_R26` 附加调试路径。
- **核心能力**：
  - 自动检查并引导安装 `.NET 8.0+ SDK` 与 `Saury.Revit.Template` 模板。
  - 交互式确认合法 C# 命名空间与目标目录，一键生成完整的 MVVM + DI 架构工程（含 `Application.cs`、`Host.cs`、Ribbon 图标样式、自动部署至 `Addins\2026` 的 `Debug_R26` / `Release_R26` 构建配置）。
  - 支持在既有模板项目中按统一分层规范新增 Command、WPF View、ViewModel 与 Service。
- **常用调用示例**：
  - `用 saury-revit 创建一个名为 Acme.WallTools 的 Revit 2026 插件项目并验证编译。`

#### 5. [`revit-api`](skills/revit-api/) — Revit 2026 离线精准 API 查询参考
- **解决什么问题**：LLM 直接凭预训练记忆写 Revit 二次开发代码时，常会幻觉出不存在的方法重载或混用旧版已废弃接口。
- **核心能力**：
  - 内置基于 `RevitAPI.dll v26.0.4.0` 构建的完整离线检索库，覆盖 **30 个命名空间、2,724 个类型**。
  - 针对不含明确类名的模糊业务诉求（如“实现 DMU 动态模型更新”、“监听链接文件加载阶段”），强制先做技术概念拆解预研，再通过 `search_api.py` 与 `extract_page.py` 精确提取类成员、构造函数重载签名、继承关系与 Remarks 注意事项。
  - 附带 11 套高频 C# 核心开发模式代码范例（元素过滤、事务与事务组、几何提取、Ribbon 按钮等）。
- **常用调用示例**：
  - `查一下 Revit 2026 里 FilteredElementCollector 和 IUpdater 的准确签名与用法示例。`

#### 6. [`revit-automate-test`](skills/revit-automate-test/) — Revit 插件真机部署与 UI 自动化测试
- **解决什么问题**：插件编译成功并不代表交付可用——代码混淆（如 Confuser）破坏元数据、MSI 安装遗漏依赖、`.addin` 路径错误、WPF 参数窗口交互异常等问题只能在真实宿主环境中暴露。
- **核心能力**：
  - **分层前置门禁**：启动重量级 Revit 前，先用 `Test-DotNetAssemblyLoad.ps1` 做程序集加载冒烟（秒级捕获 `BadImageFormatException` 与混淆元数据损坏），再用 `Get-RevitAddinDeployment.ps1` 核验 `.addin`、文件版本与哈希。
  - **真机宿主冒烟与日志取证**：安全拉起独立 Revit 进程，自动采集最新 Revit Journal 中的 `API_SUCCESS` 证据与插件业务日志。
  - **WPF / Ribbon UI Automation 驱动**：通过 `Invoke-RevitWpfUiAutomation.ps1` 导出控件树、点击功能区按钮、修改 WPF 输入框/单选复选框，并在模型视图指定坐标执行鼠标拾取，完成端到端闭环验证。
- **常用调用示例**：
  - `用 revit-automate-test 验证当前打包后的插件在 Revit 真机中的加载状态，并跑通参数窗口创建构件的 E2E 测试。`

---

### 三、文档处理与内容发布工具

#### 7. [`pdf-patch`](skills/pdf-patch/) — 扫描版 / 图片型 PDF 局部文字无痕修补
- **解决什么问题**：纯图像扫描版 PDF（如扫描公文、合同、图纸说明）没有可编辑文本层，直接用常规 PDF 编辑器覆盖会留下刺眼白底色块、字体字重失真或多次保存后整页模糊。
- **核心能力**：
  - 使用 `inspect_pdf.py` 与 `find_dark_runs.py` 在高倍渲染图上按暗像素分布精确测定单字/短语像素边界。
  - 自动采样目标周围真实纸张亮部底色并注入微量确定性噪点自然遮盖原字，使用 `font_variants.py` 生成仿宋、宋体、楷体等多字号实景对比样张，微调基线、描边字重、灰度与高斯柔化以匹配扫描质感。
  - 每次迭代均从原始 PDF 单次重绘合成（杜绝累积模糊），自动保留其余未改页面并输出局部放大截图对比验视。
- **常用调用示例**：
  - `用 pdf-patch 把这份扫描版 PDF 第 1 页第 3 行的错别字修补为“为”，保持原公文仿宋字体和纸张底色一致。`

#### 8. [`typos`](skills/typos/) — Typos 博客管理

原 `typos-publish` 已整合进 `typos`。通过 `npx skills add Hopesy/skillhub --skill typos -g` 安装。迁移旧版时先保存本地配置，确认新入口正常后再移除旧版。

- 通过 [JSON 命令](skills/typos/references/resources.md) 使用 Typos 1.3 的 24 个操作。运行 `node scripts/typos.mjs GET me` 核对权限，读取文章、日常、瞬间、评论、首页与统计。JSON 写操作默认预检，确认后加 `--apply`。
- [Markdown 发布](skills/typos/references/publishing.md)保留单篇、批量和图床处理。
  - 在不改动原文件正文的前提下，自动提取文章标题、生成简短语义化英文 `kebab-case slug`（非拼音或日期）、提炼单句摘要与 1–3 个分类标签。
  - 在上传图片前用 `upload.mjs --check` 核对 Typos 1.3+ 的授权。确认目标站点、slug、元数据、可见性及图床目标后写入，批量任务可汇总确认。私密文章返回后台保存结果，公开文章附访问链接。
  - 明确更新已有文章时使用 `--update` 按 slug 执行 PUT，省略日期与可见性时保留原值。旧站沿用 POST，同 slug 会覆盖已有内容。
  - 本地图片自动转存：Typos 站点本身没有图片上传接口，发布前 `scripts/upload-images.mjs` 会扫描正文里的本地图片引用（`![](相对/绝对路径)`、`<img src>`），逐张上传到自建图床（CloudFlare-ImgBed 风格 `POST /upload`，`Authorization: Bearer <API Token>`，multipart 字段 `file`），并把正文引用替换为图床 URL；任意一张失败即中止发布、不改写文件，`--dry-run` 可先预览。
- 多个客户端可共用 `~/.config/typos/config.json`，格式见[配置示例](skills/typos/config.example.json)。也可使用技能目录内的 `config.json` 或成对设置环境变量 `TYPOS_URL` 和 `TYPOS_TOKEN`。本地图片使用 `imageHost` 独立配置图床凭据。
- 常用请求示例
  - `看看 Typos 最近七天的访问趋势，列出待回复的评论。`
  - `把这篇 Markdown 文章发布到我的 Typos 博客（或批量发布 docs/posts/ 下的三篇文章）。`

---

## 仓库目录规范与开发新技能

```text
skills/
└── <skill-name>/             # 小写字母 + 连字符，与 frontmatter name 一致
    ├── SKILL.md              # 必需：技能触发描述（description）与核心执行指令
    ├── README.md             # 可选：面向人类阅读的用法示例与测试说明
    ├── agents/openai.yaml    # 可选：UI 面板展示名称与默认提示词
    ├── references/           # 可选：按需加载的详细规范、API 索引或契约文档
    ├── scripts/              # 可选：确定性可执行脚本与单元测试
    └── data/                 # 可选：离线结构化数据包
```

新增或修改技能后：
1. 确保 `SKILL.md` 顶部包含合法的 YAML Frontmatter（`name`、`description`、`license`、`metadata`），且正文保持精简、将大段参考资料拆入 `references/` 按需读取。
2. 若包含脚本与测试（如 `harness-run`、`code-review`），在提交前运行对应的 `unittest` 套件并使用 `quick_validate.py` 核验技能格式。
3. 推送到 GitHub 后即可通过 `npx skills add Hopesy/skillhub --skill <skill-name>` 分发安装。

## 许可

MIT
