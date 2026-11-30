# 2026-11-30 · Agent 链路低风险修补与自动分流（Prompt 快照）

> 本文件是本次会话的 prompt 快照与施工范围记录，按本目录约定：
> **用户原话 → AI 研判 → 用户拍板 → 改动清单 → 验证 → 提交计划**。
>
> 状态：施工中。代码提交见文末「提交计划」，每落一笔就补一行 hash。
> 行号标注为 **2026-11-30 当前工作区** 的位置；跨 commit 会漂，引用时以函数名为准。

---

## 一、用户原话（本次会话）

1. 「你看看这个项目，他的 agent 链路很烂，工具调用也不完美，能不能给我点建议」
2. 「我里面有个 agent 模式，开了会多走一步思考，你说这个要不要保持常开，速度会慢一点，但是他会准确多。然后这个 agent 模式的工具有点问题，就是加两个不同代办，只能添加一个就是他工具可能撞车了，你检查一下给我个评估」
3. 「这是原话：帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房。你把两轮对话要我排版进行修补的给我，时间剩余 2 天」
4. 「按你推荐的但是选风险小的」
5. 「agent 分流我也感觉可以做，现在思考确实太呆子了」
6. 「要保存 prompt 快照，和细粒提交」

---

## 二、AI 研判（证据）

### 2.1 Agent 模式不是「多一步思考」

Agent 模式在 `main.py:_chat_impl` 里短路进 `_run_agent_loop`（当前约 `:3409`），
跳掉的是加/删/改/完成/列表这些确定性快路；确认、课表导入、材料这些红线仍在它之前。

- 确定性加待办（规则命中）：**0 次模型调用**，亚秒级；
- Agent 模式（规则命中）：**2~3 次模型调用**（工具轮 + 最终答），约 4~10 秒；
- Agent 模式（规则没命中）：分类 1 次（p50 4.2s，见 `intent.py` 的 `CLASSIFY_TIMEOUT` 注释）+ 2~3 次，约 8~15 秒。

结论：**不建议全局常开**。它是演示模式；产品默认应保留确定性快路，只把「规则接不住 / 多目标」的句子分流给 Agent。

### 2.2 「加两个待办只出一个」是三层都只支持一张卡

最小复现（假模型一次返回两个工具调用，走 `AgentEngine.run`）：

| 模型这一轮调的工具 | 引擎最终留下 |
| --- | --- |
| 同一个工具 ×2（两个不同标题） | 2 张 ✅ |
| `propose_todo_tool` + `propose_todo_slots_tool` | **1 张（后一个）** ❌ |
| `propose_todo_mode_tool` + `propose_todo_tool` | **1 张（后一个）** ❌ |
| `propose_slots` ×2 | **只留最后一个** ❌ |

三层原因：

1. **引擎提案累积**：`engine.py` 的 `same_kind = all(...)` 只在 kind 相同时追加，否则整组替换；
   `propose_slots` 那一支更是 `self.options = normalize_slot_cards(raw)` 直接覆盖。
2. **前端只渲染最后一张**：`student.html` 的 `modeCards[modeCards.length - 1]`、
   `slotsCards[slotsCards.length - 1]`。
3. **暂存只取第一张**：`_pending_todo` / `_pending_todo_mode` / `_pending_todo_slots` 都 `return` 第一个；
   `_lone_todo_pick` 还要求「恰好一张」。

不是工具名撞车，是**多卡链路三层都只设计了一张**。

### 2.3 现有可复用的正确链路

- 批量卡 `todo_add_batch` 已存在（`main.py` 的 `_material_card`，约 `:1377`）；
- 写入口 `/api/todos/items_add` 已存在（`main.py` 约 `:7058`），逐条校验后整批写；
- 前端已能渲染 `todo_add_batch` 的勾选框（`student.html` 约 `:1608`）；
- 因此「两件不同的事」不需要动多卡链路，**一次批量提案 + 一张批量卡**即可绕开三层问题。

---

## 三、用户拍板

### 3.1 做（低风险子集 + 用户点名的分流）

| ID | 内容 | 风险 |
| --- | --- | --- |
| **A7** | 批量卡 `propose_todos_batch(items)`：一次出多件不同的事；复用 `propose_todo_tool` 解析/挑时段；进 pending；prompt 加多件事规则；前端批量卡文案去材料味 | 低 |
| **A5** | 分类层用 `response_format=json_object`，不再只靠正则抠 `{...}` | 低 |
| **A4** | 引擎护栏：同一 `(name, canonical args)` 第二次调用注入提示并跳过；工具结果 >4k 做 head+tail 截断（提案类先解析再截断） | 低 |
| **A2** | 提案类工具 schema 硬约束：`enum` / `minimum` / `maximum` / `pattern` / `additionalProperties:false` | 低 |
| **A1** | `options_json` → `options: array<object>`；`courses_json` → `courses: array<object>`；旧字段保留一版兼容 | 低 |
| **B8** | 「早上」从 07:00 起手调到 08:00 起（产品口径，演示前定） | 低 |
| **B7** | Agent 自动分流：**多目标/多动作**句子自动走 Agent；简单高置信句仍走确定性快路；显式 `agent_mode=true` 仍全走 Agent；可用环境变量关闭 | 中（用户点名要做） |
| **C1** | 多待办专项用例：两个不同待办、A 有时间 B 没时间、混合工具 | 低 |

### 3.2 本次不做

| ID | 内容 | 原因 |
| --- | --- | --- |
| **A3 / A3-lite** | 全量工具返回值结构化 | 工时 6~10h，两天不够；A1 做完后收益下降 |
| **A6** | 无歧义意图 `tool_choice="required"` | 中风险，可能逼出错误工具；先靠 A7 的 prompt 规则 + B7 分流 |
| **B1** | 引擎提案累积策略重构 | A7 已绕开「两个待办」；混用工具的其他场景登记为后续 |
| **B2 / B3** | 前端多卡渲染 / 暂存多卡取用 | A7 后多卡场景变少；登记为后续 |
| **B4 / B5 / B6** | 工具粒度合并 / 描述瘦身 / 会话状态对象 | 回归面大或赛后来不及 |
| **D1** | 确定性兜底（「一个…一个…」直接出批量卡） | 用户明确「先不加」；Day 2 真模型 10 次 <8 次再回来考虑 |

---

## 四、两轮对话目标（本次验收的原话）

**第 1 轮**

> 学生：帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房

Agent 调 **一次**：

```json
{"items":[
  {"title":"去图书馆","when":"周六早上"},
  {"title":"去健身房","when":"周日"}
]}
```

屏幕出**一张** `todo_add_batch` 卡，两条都勾选：

```
📋 我提出 2 条要排的事（不是你的那条取消掉，再点【加入日程】）：
☑ 图书馆   2026-12-05（周六）08:00-09:30
☑ 健身房   2026-12-06（周日）08:00-09:30
[✅ 加入日程]
```

**第 2 轮**

> 学生：点【加入日程】（或回「确认」）

系统走 `/api/todos/items_add` 逐条复核空档后写入两条，回执：

```
✅ 已加入日程：图书馆｜2026-12-05（周六）08:00-09:30；健身房｜2026-12-06（周日）08:00-09:30
```

任何一条冲突：整批拒并点名第几条（现有接口行为，不改成写一半）。

---

## 五、施工清单（按提交顺序）

### A7 · 批量待办卡

- `app/modules/planner.py`
  - 新增 `propose_todos_batch(items)`：逐项调用 `propose_todo_tool` 复用日期/空档/问句/周期守卫；
    成功的进 `items`，失败的进 `missing`；返回 `{"__proposal__": {"kind":"todo_add_batch", ...}, "human": ...}`。
  - 新增 `propose_todos_batch_tool_tool()`：schema 用**真数组** `items: array<object>`。
  - 注册进 `build_tools()` 与 `build_scheduling_tools()`。
- `app/main.py`
  - `_remember_todo_options` 最前面加 `todo_add_batch` 分支，确保进 pending、`_any_pending` 可见、刷新不丢。
  - `ASSISTANT_RULES` 加一条：一句话两件及以上不同的事 → 必须调 `propose_todos_batch` 一次，
    不许逐件调单件工具。
- `app/static/student.html`
  - `todo_add_batch` 文案去材料味：「我提出 N 条要排的事」「这几条没写日期或钟点」。
- 测试：工具级 + 引擎级 + pending 级 + `/api/todos/items_add` 两条写入。

### A5 · 分类 JSON mode

- `app/llm/client.py`：`chat()` / `chat_stream()` 支持 `response_format` 透传（仅判定层使用）。
- `app/agent/intent.py`：`classify_with_llm` 传 `{"type":"json_object"}`；保留现有正则兜底；
  上游不支持时（400/格式错）回退老路，不静默丢判定。
- 测试：请求体含 `response_format`；模型回纯 JSON 能解析；回带围栏的 JSON 仍能兜住。

### A4 · 引擎护栏

- `app/agent/engine.py`
  - 同一 `(name, canonical_json(args))` 第二次调用：注入一条 system 提示「同样参数已调过，换参数或直接回答」并跳过执行；
    第一次结果是 error 时允许重试一次（避免把临时失败当死循环）。
  - 工具结果 > 4096 字符：head + tail 截断；提案类结果先解析 `__proposal__` 再截断，避免把提案尾巴切掉。
- 测试：重复调用只执行一次；长结果被截断且提案仍在；error 后允许重试。

### A2 · 提案工具 schema 硬约束

- 覆盖：`propose_course_change`（`op` enum、`day` 1~7）、`propose_todo_*`、`propose_slots`、`propose_todos_batch`。
- 日期 `pattern: ^\d{4}-\d{2}-\d{2}$`，钟点 `pattern: ^\d{2}:\d{2}$`。
- 顶层 `additionalProperties: false`，所有可选字段显式声明。
- 测试：逐个 schema 断言 enum/min/max/pattern/additionalProperties。

### A1 · options / courses 真数组

- `app/modules/planner.py`
  - `propose_slots` 增加 `options` 参数（array）；`options_json` 保留兼容。
  - `propose_timetable_change` 增加 `courses` 参数（array）；`courses_json` 保留兼容。
- `app/agent/engine.py`：`propose_slots` / `propose_timetable_change` 特判同时认新数组和旧字符串。
- 测试：新字段可用、旧字段仍可用、两种都给时新字段优先。

### B7 · Agent 自动分流

- `app/main.py`
  - 新增 `_auto_agent_reason(message, rule_hit, sem_intent)`：只认**多目标/多动作**（两个/两件/分别/一个…一个…/还有/顺便/然后/再）
    且意图是加/删/改/完成/列表时返回原因；否则返回空。
  - `_use_agent = _agent_mode or bool(_auto_reason)`；短路条件从 `_agent_mode` 改成 `_use_agent`。
  - `meta["agent_mode"]` 记实际是否走 Agent；trace 补一条「自动分流：多目标 → Agent」。
  - 环境变量 `CAMPUSTIME_AGENT_AUTO`（默认 `1`）可关。
- 测试：简单「加个健身」不调引擎；原话多待办走引擎；显式 `agent_mode=true` 永远走；env=0 关闭。

### B8 · 早上时段口径

- `app/modules/planner.py` 的 `_prefer_window`：`早上/早晨/一早` 从 `6*60` 改 `8*60`；
  `上午` 保持现有口径（或一并 8:00，按演示口径定）。
- 测试：`pick_free_slot("周六","早上")` 不早于 08:00。

---

## 六、验证

1. 新增 C1 三条用例全绿；
2. 相关既有测试全绿（至少 `test_31` 工具白名单、`test_82` 只读池、`test_98` 改期工具、`test_49` 流式）；
3. 原话端到端：
   - 假模型：一次 `propose_todos_batch` → 一张卡两条；
   - 真模型 10 次：≥8 次出批量卡（低于 8 次再回来讨论 D1）；
4. 回归：简单「加个健身」仍走确定性快路，不被自动分流带走。

---

## 七、提交计划（细粒）

每笔只含一个主题，不与别的混：

1. `docs(#127): prompt 快照 —— Agent 链路低风险子集与自动分流`
2. `feat(#127): A7 批量待办卡 propose_todos_batch`
3. `feat(#127): A5 分类层 JSON mode`
4. `feat(#127): A4 引擎去重与结果截断`
5. `feat(#127): A2 提案工具 schema 硬约束`
6. `feat(#127): A1 options/courses 真数组`
7. `feat(#127): B7 Agent 自动分流`
8. `fix(#127): B8 早上时段 08:00 起`
9. `test(#127): C1 多待办专项用例`

> 注：`#127` 为本次批次的总号；若仓库已有对应工单号，按实际号替换，不改已提交的旧号。

---

## 八、不做的事（本批红线）

- 不碰 `app/data/kb.json`（工作区里那处与本次无关的改动）；
- 不碰前端除 `todo_add_batch` 文案以外的布局/交互；
- 不重构 28 个确定性分支、不合并四层判官、不改写库权限；
- 不做确定性兜底（D1），除非真模型 10 次测试低于 8 次；
- 不一次性提交全部改动：每笔提交前跑对应测试，提交后记录 hash。

---

## 九、施工结果（2026-11-30 夜）

**状态：低风险子集已落地，全量 6126 项 / 0 失败（118 批）。**

### 9.1 提交清单（实际 hash）

| # | 提交 | 内容 |
| --- | --- | --- |
| 1 | `2117ace` | docs(#127) 本快照 |
| 2 | `6bc1ddf` | feat(#127) A7 批量待办卡 propose_todos_batch |
| 3 | `177865e` | feat(#127) B7 Agent 自动分流 |
| 4 | `afa3e9f` | feat(#127) A5 分类层 JSON mode |
| 5 | `2fb01fd` | fix(#127) B7 reasons 用 append，保持 test_81 A3 计数口径 |
| 6 | `b0e8a07` | feat(#127) A4 引擎去重与结果截断 |
| 7 | `cbe46e7` | feat(#127) A2 提案工具 schema 硬约束 |
| 8 | `cd83cfb` | feat(#127) A1 options/courses 真数组 |
| 9 | `e01bdf3` | fix(#127) B8 早上时段 08:00 起 |
| 10 | `d052e28` | test(#127) 同步 B7/A4 后的三处护栏口径 |
| 11 | `a6f43b2` | fix(#127) 前端 Agent 分流文案与状态标 |

### 9.2 新增护栏

| 文件 | 项数 | 守什么 |
| --- | --- | --- |
| `tests/test_119_todos_batch.py` | 17 | 一句话多件事 → 一张批量卡；两条都写；一条坏整批拒 |
| `tests/test_120_agent_auto_routing.py` | 17 | 多目标走 Agent、简单句走快路、显式开关仍全走、前端文案同步 |
| `tests/test_121_classify_json_mode.py` | 11 | JSON mode 透传、旧桩不被硬塞、上游不支持时回退 |
| `tests/test_122_engine_guardrails.py` | 11 | 同参数第二次跳过、错误可重试一次、4k 截断、提案先解析 |
| `tests/test_123_tool_schema_constraints.py` | 20 | enum / min-max / pattern / additionalProperties |
| `tests/test_124_options_courses_arrays.py` | 15 | 新数组/旧字符串/新优先、引擎两种形状都认 |
| `tests/test_125_morning_window.py` | 4 | 「早上」08:00 起、「下午」原口径不动 |

### 9.3 与施工计划的偏离（都按实测登记）

1. **A7 工具计数**：`planner.build_tools()` 13 → 14；`test_82` 的 planner 挂载数 26 → 27。
   两处都写明了新出口是 `propose_todos_batch`（只读、只出卡），不是放宽判据。
2. **A4 改变了回灌文本**：`content: str(result)` → `content: tool_content`，
   `tool_content` 仍是原文（只对 >4k 做 head+tail），不是 `public_view`；
   `test_81` A6/A7 的判据随之改成"模型那份不是 public_view、且截断函数不是脱敏函数"。
3. **`_trace` 出口 4 → 5**：新增「🔁 重复调用已跳过」；`test_97` E8、`test_79` E→A9 已登记。
4. **短路开关 `_agent_mode` → `_use_agent`**：`test_61` 调用点名分、`test_82` A12、
   `test_83` 短路块判据都改成认 `_use_agent`；三个操作数与位置次序一条没放松。
5. **B8 的「下午」档**：代码原口径是 12:00 起手，不是 14:00；`test_125` 按实测改成 12:00。
6. **前端文案同步**：服务端 B7 上线后，设置页原「默认关」会误导。已改成
   「Agent 模式（多步推理 / 自动分流）」：默认自动、勾上=每句都走；
   勾选标签改成「每一句都走多轮推理（更慢；不勾也会自动分流）」；
   状态标改成「Agent 模式（全部）」。请求协议没动（布尔仍表示"每句都走"）。
   `test_82` E4、`test_120` W6 钉住新文案。

### 9.4 还没做的验证

- **真模型 10 次原话测试没跑**：本机没有可用 Key（全量日志里是"还没配置大模型密钥"）。
  目前用假模型端到端证明了"一次 `propose_todos_batch` → 一张卡两条 → `/api/todos/items_add` 两条都写"。
  演示前请在配了 Key 的机器上跑 10 次原话：
  「帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房」。
  **≥8 次出批量卡** = 达标；低于 8 次再回来讨论 D1（确定性兜底）。
- A3（全量工具返回值结构化）、A6（强制 tool_choice）按计划放赛后；
  A6 若要做，先补"强制调用也可能逼出错误工具"的对照用例。
