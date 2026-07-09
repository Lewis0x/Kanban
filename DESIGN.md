# DESIGN: 版本趋势追踪并入 Kanban（tab 化）

日期：2026-07-08 ｜ 状态：已获用户批准 ｜ 来源：合并 `Lewis/jira`（版本问题追踪系统）到本看板

## 0. 目标与非目标

**目标**：一个看板 UI 两个 tab——「实时看板」（现有功能原样）+「版本趋势」（指定 affectedVersion 的问题总量/部门/状态/需求状态随日期变化 + 当日明细，口径与实时看板 `config.jql_filters` 一致），采集、存储、配置、凭据全部收敛进本项目。

**非目标（本轮不做）**：
- 不改 `Lewis/jira` 任何文件（双轨过渡，老定时任务照跑；验收后另行归档）。
- 不切换 Windows 计划任务到新入口（只交付 CLI 脚本与文档，切换动作留验收后）。
- 不做 SQLite、不做多用户、不做版本对比视图。

## 1. 架构与代码落点

全部改动在本仓库（Kanban 子模块，分支 `feature/version-trend-tab`）：

```
app/version_tracking.py                    # 核心：采集、统计、JSON 存取、趋势组装（纯函数为主）
scripts/collect_version_snapshot.py        # CLI 采集入口（未来计划任务调用）
scripts/migrate_version_tracking_excel.py  # 一次性 Excel→JSON 迁移
static/vendor/chart.umd.min.js             # Chart.js 4.x 本地 vendor，零外网依赖
static/trend.js                            # 趋势 tab 前端逻辑（独立于 app.js）
storage/version_tracking/<版本slug>/<YYYY-MM-DD>.json   # 快照存储（gitignore）
tests/test_version_tracking.py, test_version_routes.py, test_migrate.py
```

## 2. 数据模型

快照文件：每版本每天一个 JSON，`版本slug` = 版本名空格→`_`（`ZWCAD2026 2.0` → `ZWCAD2026_2.0`）。同日重复采集覆盖（幂等）。写入先写 `.tmp` 再 `os.replace`（原子，防半截文件）。

```json
{
  "version": "ZWCAD2026 2.0",
  "date": "2026-07-08",
  "collected_at": "2026-07-08T10:00:00+08:00",
  "jql": "project = ZWCAD AND affectedVersion = \"ZWCAD2026 2.0\"",
  "total_issues": 123,
  "status_counts": {"Closed": 40},
  "department_counts": {"算法组": 30},
  "requirement_status_counts": {"已验证": 20},
  "issues_detail": [
    {"key": "ZWCAD-1", "summary": "…", "status": "…", "department": "…",
     "requirement_status": "…", "assignee": "…", "task_owner": "…"}
  ]
}
```

统计口径与老系统一致：部门 = Task Owner 经 `department_mapping` 映射，未匹配归「其他」；需求状态空值归「未设置」。

## 3. 配置收敛

Jira 地址/凭据唯一来源 `config/jira_auth.yaml`（消灭老代码里硬编码在 `jira_jql_to_excel.py` 的真实账号密码）。新增节：

```yaml
version_tracking:
  target_versions: ["ZWCAD2026 2.0"]
  trend_days: 30
  requirement_status_field: customfield_10303
  department_mapping: {陈兴: 算法组, …}   # 从老 config/jira_export_config.json 全量搬入
```

- `task_owner_field`（customfield_13100）复用顶层已有配置，不重复定义。
- `config.py::load_config` 解析该节并给默认值（缺节 = 功能禁用态，`target_versions` 为空）。
- `jira_auth.example.yaml` 同步加示例。

## 4. 采集链路

- **JQL 独立构建**：`project = ZWCAD AND affectedVersion = "X"`（2026-07-09 由 fixVersion 改为 affectedVersion，与实时看板 `config.jql_filters` 同口径，两个 tab 的问题总数才对得上），**绕过** `build_search_jql`（否则会被看板 `jql_filters` AND 污染）。`JiraClient` 新增 `get_issues_by_raw_jql(jql, fields)`：分页逻辑与现有方法一致，但不拼配置过滤、fields 可指定、**不拉 changelog**。
- 采集 fields：`summary, status, assignee, versions` + `task_owner_field` + `requirement_status_field`。
- 核心入口 `collect_and_save(cfg, version) -> snapshot`，CLI 与 HTTP 端点共用。
- CLI：`python scripts/collect_version_snapshot.py [--version X | --all] [--config PATH]`；任一版本失败退出码非零；输出前置 UTF-8 reconfigure（Windows 终端 GBK 问题）。

## 5. API（Flask 路由，加在 create_app 内）

| 端点 | 作用 | 错误 |
|---|---|---|
| `GET /api/version_tracking/versions` | 配置版本列表 + 每版本快照天数、最新日期 | 功能禁用→空列表 |
| `POST /api/version_tracking/collect?version=X&confirmed=true` | 采集今日快照并落盘 | 未 confirmed→400；version 不在配置→400；Jira 失败→502 |
| `GET /api/version_tracking/trend?version=X&days=30` | dates + total 序列 + 已解决/进行中/待处理三序列 + 部门/状态/需求状态 series | 无任何快照→404 |
| `GET /api/version_tracking/snapshot?version=X&date=D` | 单日明细行 | 无该日→404 |

- 「已解决/进行中/待处理」归类复用现有 `status_mapping`（与看板列口径一致；不再硬编码状态名清单——这是相对老系统的行为变化，属预期改进）。
- 趋势日期轴只含实际存在的快照日（缺采日留空洞，同老行为）；series 对齐补 0。

## 6. 前端

- `index.html`：header 下加 tab 栏「实时看板 | 版本趋势」。现有区块整体包进 `#tab-board` 容器（内容零改动）；新建 `#tab-trend`。切换 = display 显隐 + URL hash（`#board`/`#trend`），刷新保持所在 tab。
- 趋势 tab 自上而下：版本下拉 + 天数（30/60/90）+「采集今日快照」按钮（走 confirmed 确认，复用「从JIRA更新」的交互模式）+ 最近采集时间 → 四图：① 总量+三态折线 ② 部门趋势折线+当前分布饼图 ③ 状态堆叠柱 ④ 需求状态堆叠柱 → 日期选择 + 当日明细表（Key 链接到 Jira issue）。
- 懒加载：首次切入趋势 tab 才请求数据。Chart.js 只从本地 vendor 加载。
- JS 风格与 app.js 一致（vanilla、fetch、无框架）；趋势逻辑独立 `trend.js`。

## 7. 迁移（一次性）

`scripts/migrate_version_tracking_excel.py --input "D:\Work\Lewis\jira\report\version_tracking_*.xlsx" [--out storage/version_tracking]`

- 移植老 `version_tracker.load_historical_data` 的启发式扫行解析（一次性工具，够用即可）。
- 聚合数据必迁；老 sheet 里的明细行 best-effort（解析出来就带，否则该日 `issues_detail: []` 并打印告警）。
- 只读源文件，不删不改；重跑覆盖目标 JSON（幂等）。

## 8. 错误处理要点

- 采集失败：不落盘任何文件，HTTP 502 带 Jira 原始错误；CLI 打印并继续下一版本。
- 快照 JSON 损坏：读取端跳过该日并告警（不炸整条趋势）。
- 配置缺 `version_tracking` 节：`/versions` 返回空列表，前端趋势 tab 显示「未配置目标版本」引导文案。

## 9. 测试

- 统计函数：fixture issues → 三组 counts（含未匹配部门→其他、空需求状态→未设置）。
- 存储：roundtrip、原子写、slug 生成、同日覆盖。
- 趋势组装：多日、缺日空洞、status_mapping 归类。
- 路由：注入 fake client（沿用 tests/test_routes.py 模式），覆盖 200/400/404/502。
- 迁移：迷你 fixture xlsx → JSON 断言。
- 验收基线：现有 54 测试全绿 + 新增 ≈20；真机起 Flask 验两个 tab 实际渲染（产物层验证）。

## 10. 实施方式

设计/审核 = Fable 5 主会话；实施 = Sonnet 5 子 agent 按任务分发，产物逐个回主会话审 diff + 跑测试。提交遵循 Conventional Commits，全程不推送（等用户发布指令）。

---

# 附：UI 美化设计（2026-07-08，用户经视觉稿选定）

方向 **B：Claude 暖色 Light**（视觉稿三选一）+ 增强项 **1 状态色系统 / 2 表格精修 / 3 衬线标题**（4 加大留白未选，密度保持现状）。

## 设计令牌（styles.css 顶部 :root 定义，全文件引用变量）

| 令牌 | 值 | 用途 |
|---|---|---|
| `--bg-page` | `#FAF9F5` | 页面底（米白纸感） |
| `--bg-panel` | `#FFFFFF` | 面板/图表卡 |
| `--bg-inset` | `#F5F4EE` | 内嵌块（jqlPreview、表头、ghost 按钮） |
| `--bg-card` | `#FDFCF8` | 看板卡片/汇总卡 |
| `--bg-zebra` | `#FBFAF6` | 表格斑马纹偶行 |
| `--bg-hover` | `#F5F1E8` | 表格行悬停 |
| `--border` | `#E8E6DC` | 常规边框 |
| `--ink` | `#141413` | 主文字 |
| `--ink-2` | `#5E5D59` | 次级文字 |
| `--ink-3` | `#87867F` | 弱化文字/轴标签 |
| `--accent` | `#C96442` | 主按钮/激活 tab 下缘/链接/甘特条 |
| `--accent-hover` | `#B5583A` | 主按钮悬停 |
| `--status-todo` | `#87867F` | To Do 列 |
| `--status-wip` | `#B8860B` | In Progress 列 |
| `--status-review` | `#7C5CBF` | 审核中列 |
| `--status-done` | `#4F8A3D` | Done 列 |

字体：正文 `-apple-system, "Segoe UI", "Microsoft YaHei", sans-serif`；标题（h1/h2/h3）`Georgia, "Songti SC", SimSun, serif`。数字列 `tabular-nums`。

## 图表调色盘（dataviz 验证器全项 PASS，白面板，最差相邻 CVD ΔE 28.6）

`#C96442 #0E9384 #B8860B #7C5CBF #4F8A3D #3F7FC2 #A63D40 #C2588F`（固定顺序分配，不按余数循环重染）；Chart.js 全局：文字/轴 `#87867F`，网格 `#EAE8DE`，图例圆点。总量线固定 `--ink`，已解决/进行中/待处理三线固定绿/琥珀/灰（与状态色一致）。

## 组件规则

- 状态色系统：`renderCards` 给每列加 `col-todo/wip/review/done` class（列名→状态映射），列头加色点，卡片左缘 3px 状态色条。
- 表格（metrics/reopened/newIssue/vtDetail）：去竖线、斑马纹、悬停、表头 `--bg-inset` + 小号大写间距标签风。
- tab：激活项白底 + `--accent` 2px 下缘；未激活 `--ink-3`。
- 主按钮（从JIRA更新/采集今日快照）实心 `--accent`；其余按钮描边白底。
- 不改任何布局尺寸/密度、不改 HTML 结构语义、不动后端。

## 交互微调（2026-07-08 接管续做）

- 周期总结：六张数字卡常显，长文本区默认收起；`展开总结/收起总结` 按钮只控制 textarea + 复制按钮，不影响看板、指标或甘特刷新。展开时重新计算 textarea 高度，避免长总结挤占首屏。
- 趋势折线：单日快照时加大点半径，多日时回到较小点；tooltip 使用 index 模式，一次展示同一天所有系列；y 轴强制整数刻度，x 轴显示 `MM-DD` 简写。
- 图表卡：canvas 固定 260px 视觉高度，关闭 Chart.js 默认宽高比，避免环形图把同一行折线卡片拉出大片空白。
- 堆叠柱：段间使用白色 2px 分隔、圆角、限制柱宽和柱占比，避免类目多时糊成一整块。
- 当前部门分布：饼图升级为环形图，中心显示当日总数；配色仍使用已验证的固定暖色序列。

---

# 附：版本驾驶舱（2026-07-09，趋势 tab 二期）

目标：把「版本趋势」从统计展示升级为版本管理驾驶舱。范围 = 前文讨论的 1+2+3+4+5+6（收敛主图、净流量、守恒缺口、覆盖率口径、KPI+里程碑、图表口径调整）；老化/Reopen 监控留三期。

## 后端：`/api/version_tracking/insights?version=X&days=N`

新增分析函数（app/version_tracking.py 纯函数）+ 一个只读端点，与 /trend 并存（/trend 保持兼容不动）：

```json
{
  "version": "…", "dates": ["07-08 全序列"],
  "open_remaining": [24, 39],
  "unclassified": [9, 20],
  "stacked_status": {"resolved": [...], "in_progress": [...], "todo": [...], "other": [...]},
  "status_bucket_trends": {"待处理": [...], "进行中": [...], "审核中": [...], "已解决": [...], "其他": [...]},
  "dept_open_trends": {"算法组": [...], "DB组": [...]},
  "dept_open_latest": {"算法组": 12},
  "requirement_pct_trends": {"UNCOVERED": [82.9, ...], "NOK": [...]},
  "flow": [{"date": "2026-07-09", "inflow": 18, "outflow": 3, "added": ["Z-1"], "removed": [], "resolved_new": ["Z-2"]}],
  "forecast": {"slope_per_day": 15.0, "eta_date": null, "diverging": true, "window_days": 7},
  "kpis": {"open": 39, "net_change": 15, "resolution_rate": 52.4, "coverage_rate": 17.1,
            "milestone_name": null, "days_to_milestone": null},
  "milestones": [{"name": "RC", "date": "2026-08-15"}]
}
```

语义定义（都有单测）：
- `open_remaining[i]` = total − resolved（resolved 按 status_mapping done 桶）
- `unclassified[i]` = total − (resolved+in_progress+todo)，≥0
- 集合差（相邻快照 issues_detail 的 key 集）：`added` = 今日有昨日无；`removed` = 昨日有今日无（昨日未解决的才计入 outflow）；`resolved_new` = 两日都在且昨日非 done、今日 done；`inflow` = added 中今日非 done 的条数；`outflow` = resolved_new 条数 + removed 中昨日非 done 条数。首日无 flow 条目。
- `forecast`：对最近 min(7, N) 天的 open_remaining 做线性拟合；slope ≥ 0 → diverging=true、eta null；slope < 0 → eta = 末日 + open/|slope|（四舍五入天）。快照 <2 天 → 整个 forecast 为 null。
- `coverage_rate` = (total − Σ uncovered 状态) / total × 100；uncovered 状态集来自配置 `uncovered_requirement_statuses`（默认 ["UNCOVERED", "未设置"]）。
- `dept_open_*`：按 issues_detail 逐条（status 非 done 桶）按部门计数。
- 状态桶：todo→待处理 / in_progress→进行中 / review→审核中 / done→已解决 / 未匹配→其他。
- 里程碑：配置 `version_tracking.milestones`（map：版本名 → [{name, date: YYYY-MM-DD}]）；kpis 取未来最近一个；无配置 → null。

## 配置新增（example 加注释示例；本地 yaml 同步，不提交）

```yaml
version_tracking:
  uncovered_requirement_statuses: [UNCOVERED, 未设置]
  milestones:
    "ZWCAD2026 2.0":
      - {name: RC, date: 2026-08-15}   # 示例，用户自填真实日期
```

同时本地 status_mapping 补：已接受/等待冲刺 → todo；安装配置更新/确认中 → in_progress（example 同步注释）。「其他」桶仍保留兜底。

## 前端：趋势 tab 重排（自上而下）

1. **KPI 行**（5 张 stat 卡，暖主题样式，数字 tabular-nums 大号）：当前未解决 / 今日净变化（正=红↑ 负=绿↓）/ 解决率% / 验证覆盖率% / 距<里程碑>天数（无里程碑则隐藏此卡）。
2. **图① 构成守恒堆叠面积**（替换现总量折线）：已解决/进行中/待处理/其他 四层 stacked area（fill:true, stacked y），面积和=总量，缺口无处藏身。色：绿/琥珀/灰/#C2588F 淡化。
3. **图② 未解决余量与外推**（新）：open_remaining 实线（--accent）+ 外推虚线段（borderDash, 从末点延伸到 eta 或 +7 天）；diverging 时虚线用 #A63D40 且卡标题右侧给「⚠ 发散」徽标（HTML）。
4. **图③ 每日净流量**（新）：双向柱，+inflow（#A63D40）向上、−outflow（#4F8A3D）向下，tooltip 列出 added/removed/resolved_new 各自数量与前 5 个 key。
5. **图④ 部门未解决趋势**（替换原部门趋势口径）：dept_open_trends 多折线，沿用 VT_COLORS。
6. **图⑤ 未解决按部门**（环形图改口径）：dept_open_latest，中心数字=当前未解决。
7. **图⑥ 状态大类分布**：status_bucket_trends 5 桶堆叠柱（沿用白缝圆角规格），tooltip afterBody 列该桶当日原始状态明细（用 /trend 已有 status_trends 计算，前端合成）。
8. **图⑦ 需求状态占比**：requirement_pct_trends 100% 堆叠柱，y 轴 0-100%，tooltip 同显绝对值。
9. 时间轴里程碑：有里程碑且落在轴范围内时，用 Chart.js 内联 annotation 插件（自写 afterDraw 竖线+顶部文字，不引第三方库）画垂直虚线。

数据来源：页面同时请求 /trend（复用现有）与 /insights（新），失败降级：insights 404/500 时保留旧图集不至于白屏。

## 测试

- 分析函数 ≈12 个用例（含单快照、发散/收敛外推、added-as-done、removed-was-done 边界、unclassified 非负）。
- 配置解析 2 个（milestones、uncovered 列表默认值）。
- insights 路由 3 个（200 结构、无快照 404、未知版本 400）。
- UI 契约测试补 KPI 行与新 canvas id。

## 实施方式

两批 Sonnet 子 agent（后端 → 前端），只在 feature/version-cockpit 分支操作，禁 checkout/merge/push；每批完成后主会话核实分支与 HEAD 再审 diff。
