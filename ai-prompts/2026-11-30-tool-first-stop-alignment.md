# 2026-11-30 · 工具说明书对齐（第一站统一为候选卡）

> 本文件是本次会话的 prompt 快照与施工记录：
> **用户原话 → AI 研判 → 用户拍板 → 改动清单 → 验证 → 提交**。
> 行号标注为 **2026-11-30 当前工作区**；跨 commit 会漂，引用时以函数名为准。

---

## 一、用户原话

1. 「我现在感觉是这些工具的问题描述，因为这个工具调用的出错概率太大了，你给我整理看看」
2. 问「没定时间」第一站选哪个时：「1 卡里可以自己改时间」
3. 问 `propose_slots` 是否退役时：「2 按照推荐」
4. 「3 是啥。4 只有两天时间要不要做？」
5. 「要不要我直接把项目环境给你描述一下然后你来做，我累了」

---

## 二、AI 研判（证据）

### 2.1 不是单一 description 的问题，是「五个第一站」同时发给模型

同一句「加一件事、没说时间」，最终提示里被五处文字指向不同工具：

| 位置 | 内容 | 指向 |
| --- | --- | --- |
| `main.py` `ASSISTANT_RULES` | 先用 `propose_todo_mode_tool`，别跳过 | 二选一卡 |
| `planner.py` `build_system_prompt` 效率段 | 不要问二选一，直接 `propose_todo_tool` | 单条 |
| `planner.py` 工具用法第 1 条 | mode 是第一站，slots 别当第一站 | 二选一卡 |
| `planner.py` 工具用法 `propose_slots` 条 | 提完候选**必须**调用 | 旧候选卡 |
| `planner.py` 工具用法 `propose_todo_tool` 条 | 你的第一站 | 单条 |
| `schedule.py` `SYSTEM_PROMPT` | 不要出二选一卡，直接 `propose_todo_tool` | 单条 |

`main.py` 的确定性路径实际已改成「没定时间 → 直接摊候选卡」（`mode_to_card(self)`），
但给模型看的几段文字分别停在需求的不同版本上。`main.py` 的注释记录该交互改过七轮。

### 2.2 description 自身的三处硬冲突

- `propose_todo_mode_tool`：「没说定时间时，先用它」；`propose_todo_slots_tool`：「没指定钟点时，用这个」——同参数、同触发词。
- `propose_slots` 与 `propose_todo_slots_tool`：同一件事两把，前者要模型自己拼 4 字段 JSON，后者只给 title/when、空档由系统算。
- `propose_timetable_change` 自称「修改课表的唯一途径」，`propose_course_change` 自称「删课/加课/改单节课的首选」——两把同栏可见。

### 2.3 不是描述能修的（本次只登记，不改）

- 多卡只留一张：引擎 `same_kind` + 前端只渲染最后一张 + 暂存只取第一张（#127 快照 2.2）。
- 真机测试里的「健身显示不出来」「上传的课表有什么课」「周日三点」：样本库 / 课表导入硬信号 / 时间解析器，不是工具选择。
- 仓库没有运行时工具参数错误日志，本单不报「出错率 x%」。

---

## 三、用户拍板

1. 「没定时间」第一站：**候选卡直出**（`propose_todo_slots_tool`），理由「卡里可以自己改时间」。
2. `propose_slots`：**降级保留**，不撤池。
3. **schema `required` 本次不做**（见 §六）。
4. **描述瘦身本次不做**（只剩两天，风险最小）。

---

## 四、改动清单

### 4.1 第一站统一（纯文字）

- `app/main.py` `ASSISTANT_RULES`：
  - 没定具体钟点 → `propose_todo_slots_tool`，一次列 2~4 段；卡片能打勾、也能在「其他时间」自己改。
  - 已报准点 → `propose_todo_tool` 单条。
  - `propose_todo_mode_tool` 降为旧入口：只有学生明确问「时间归谁定」时才用。
- `app/modules/planner.py` `build_system_prompt`：
  - 工作流程第 1~3 步改为「先确认真事情 → 调 `propose_todo_slots_tool` → 才允许说勾选」。
  - 删掉「直接敲定一段」「不要问二选一」「必须调用 `propose_slots`」三条过期口径。
  - 工具用法里 mode 标旧入口、slots 标默认第一站、`propose_slots` 标旧通道、`propose_todo_tool` 只在已报准点时用。
- `app/modules/schedule.py` `SYSTEM_PROMPT`：没定时间 → 列候选卡；已报准点 → 单条。
- 同步两处代码注释（schedule 文件头、planner `build_tools` 三件工具说明）。

### 4.2 description 分工

- `propose_todo_slots_tool`：写明「默认第一站」「可打勾、也能自己改时间」「已报准点改用 `propose_todo_tool`」。
- `propose_todo_mode_tool`：写明「旧入口，默认不要当第一站」。
- `propose_todo_tool`：改为「已经定了准点时用」；保留加课红线；删掉已漂移的 `main.py:3340` 行号。
- `propose_timetable_change` 去掉「唯一途径」，改为「整表替换 / 文件导入」。
- `propose_course_change`：补「单节课增删改不要交整张表」。
- `propose_todos_batch`：补「加课不要塞进 items，走 `propose_course_change`」。

### 4.3 护栏同步

- `tests/test_94_no_card_talk.py` D3：原来钉「必须调用 propose_slots 工具」；
  现在第一站换了工具，改钉「必须调用 `propose_todo_slots_tool`」——防的是「只在文字里说」，不是钉旧工具名。
- `tests/test_05_student_views.py`：断言标题从「唯一途径」改为「整表替换/导入的通道」；
  断言本体仍只查工具已注册，未放宽。

---

## 五、验证

| 范围 | 结果 |
| --- | --- |
| 全量 `python tests/run_all.py` | **6126 项 / 0 失败（118 批）** |
| `test_06_add_things.py` / `test_05_student_views.py` / `test_17` / `test_31` | 36 passed |
| `test_42` / `test_82` / `test_83` / `test_84` / `test_94` / `test_98` 等脚本 | 各批失败 0 |
| #127 护栏 `test_119`~`test_125` | 各批失败 0 |

---

## 六、本次不做（与被否原因）

1. **schema `required`（原建议第 3 条）**：把「`propose_slots` 必须给 options」「`propose_timetable_change` 必须给 courses」写进参数 schema。
   它能堵「空调用 → 软失败 → 引擎去重吞掉重试」那条链，但属于代码变化、会碰 `test_123`/`test_124`；
   用户问「是啥」且只有两天，本批不动。
2. **描述瘦身 / 去内部字段名（原建议第 4 条）**：本批只顺手修了 `main.py:3340` 这一处已漂移行号；
   长篇瘦身（`propose_todo_change` 776 字、`propose_todo_tool` 673 字）不动。
3. **混用课表 + 待办仍只留一张卡**：本批只把「加课别塞进批量待办」写进描述；
   引擎多卡累积与前端渲染不在本批范围。
4. **真模型 10 次原话复测**：本机无可用 Key，未跑。

---

## 七、提交

| # | 提交 | 内容 |
| --- | --- | --- |
| 1 | `592207e` | fix(#127) 统一“没定时间”第一站为候选卡 |
| 2 | `918dba8` | docs(#127) 工具说明书对齐快照 |
