# -*- coding: utf-8 -*-
"""A7 护栏：一句话多件不同的事 → 一张批量卡（`propose_todos_batch`）。

现场（2026-11-30 用户原话）：
    「帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房」

旧链路会怎么坏（三层都只设计了一张卡）：
  ① 引擎 `same_kind = all(...)`：不同 kind 的提案互相替换，`propose_slots` 直接覆盖；
  ② 前端 `modeCards[modeCards.length - 1]` / `slotsCards[... - 1]` 只渲染最后一张；
  ③ 暂存 `_pending_todo_mode/slots/todo` 只取第一张。

A7 用**一次**工具调用出一张 `todo_add_batch`，把三层的"多卡"问题一次绕开；
写库仍走学生勾选后的 `/api/todos/items_add`（模型没有写权限）。

本批四组：
  T 工具级：一张卡两条 / 只给哪天也能补钟点 / 空标题不拖垮 / 全失败不出空卡 / 不写库；
  E 引擎级：一次调用 → 1 张卡、2 条 item，pending 里也是这张；
  A 接口级：`/api/todos/items_add` 两条都写；一条缺字段整批拒；
  R 回归：同一工具两次仍两张（A7 没改旧行为）、schema 是真数组、工具已挂进工具箱。
"""
import asyncio
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import (Checker, make_client, pin_now, sandbox, title,  # noqa: E402
                      wipe_todos, write_timetable)

TODAY = datetime.date.today()
D1 = (TODAY + datetime.timedelta(days=1)).isoformat()
D2 = (TODAY + datetime.timedelta(days=2)).isoformat()


def parse(raw):
    return json.loads(raw)


def main():
    c = Checker()

    # ------------------------------------------------------------ T 工具级
    title("T. 工具级：一次出卡、不写库")
    with sandbox(), pin_now(9, 0):
        from app.modules import planner as P
        from app.store import list_todos

        write_timetable([])
        wipe_todos()
        before = [t.get("id") for t in list_todos()]

        raw = P.propose_todos_batch([
            {"title": "去图书馆", "date": D1, "start": "10:00", "end": "11:00"},
            {"title": "去健身房", "date": D2, "start": "14:00", "end": "15:00"},
        ])
        card = parse(raw).get("__proposal__") or {}
        items = card.get("items") or []
        c.check("T1 一张卡、两条 item",
                card.get("kind") == "todo_add_batch" and len(items) == 2,
                (card.get("kind"), len(items)))
        c.check("T1-bis 每条都有日期与起止",
                all(i.get("date") and i.get("start") and i.get("end") for i in items),
                items)
        c.check("T1-ter 没写库（调用前后 id 完全一致）",
                [t.get("id") for t in list_todos()] == before, len(before))

        # 只给哪天：系统从那天的空档里补钟点（复用 propose_todo_tool）
        raw2 = P.propose_todos_batch([{"title": "去图书馆", "when": "周六"}])
        card2 = parse(raw2).get("__proposal__") or {}
        it2 = (card2.get("items") or [{}])[0]
        c.check("T2 只给哪天 → 系统补出钟点",
                bool(it2.get("start") and it2.get("end")), it2)
        c.check("T2-bis 日期按学生说的周六（不写死具体日子）",
                it2.get("date") == P._pick_date("周六"),
                (it2.get("date"), P._pick_date("周六")))

        # 一件失败、一件成功：成功的照出，失败的进 missing
        raw3 = P.propose_todos_batch([
            {"title": "去图书馆", "date": D1, "start": "10:00", "end": "11:00"},
            {"title": ""},
        ])
        card3 = parse(raw3).get("__proposal__") or {}
        c.check("T3 空标题被跳过，不拖垮整张卡",
                len(card3.get("items") or []) == 1, card3.get("items"))

        # 全失败 → error + missing，不出空卡
        raw4 = P.propose_todos_batch([{"title": ""}, {"title": ""}])
        d4 = parse(raw4)
        c.check("T4 一件都定不下来 → error，不挂空卡",
                "error" in d4 and "__proposal__" not in d4, d4)

    # ------------------------------------------------------------ E 引擎级
    title("E. 引擎级：一次调用 → 一张卡")
    with sandbox(), pin_now(9, 0):
        from app.modules import planner as P
        from app.agent.engine import AgentEngine
        from app.agent.pending import peek_pending

        class Fake:
            def __init__(self):
                self.n = 0
                self.last_usage = None

            async def chat(self, messages, tools=None, tool_choice="auto",
                           override=None, max_tokens=None):
                self.n += 1
                if self.n == 1:
                    return {"role": "assistant", "content": "", "tool_calls": [{
                        "id": "c1", "type": "function", "function": {
                            "name": "propose_todos_batch",
                            "arguments": json.dumps({"items": [
                                {"title": "去图书馆", "date": D1,
                                 "start": "10:00", "end": "11:00"},
                                {"title": "去健身房", "date": D2,
                                 "start": "14:00", "end": "15:00"},
                            ]}, ensure_ascii=False),
                        }}]}
                return {"role": "assistant", "content": "done"}

        eng = AgentEngine(llm=Fake(),
                          tools={"propose_todos_batch": P.propose_todos_batch_tool_tool()},
                          system_prompt="s", session_id="t119")
        r = asyncio.run(eng.run("帮我周末加两个代办"))
        opts = r.get("options") or []
        c.check("E1 引擎只留一张卡", len(opts) == 1, len(opts))
        c.check("E1-bis 卡里两条", len(((opts or [{}])[0].get("items") or [])) == 2, opts)
        held = (peek_pending("t119") or {}).get("options") or [{}]
        c.check("E2 pending 里存的是这张批量卡",
                held[0].get("kind") == "todo_add_batch", held)

    # ------------------------------------------------------------ A 接口级
    title("A. 接口级：/api/todos/items_add 两条都写")
    with sandbox():
        from app.store import list_todos
        write_timetable([])
        wipe_todos()
        cli = make_client()
        r = cli.post("/api/todos/items_add", json={
            "session_id": "t119a", "from_card": True,
            "items": [
                {"title": "图书馆", "date": D1, "start": "10:00", "end": "11:00"},
                {"title": "健身房", "date": D2, "start": "14:00", "end": "15:00"},
            ]})
        d = r.json() or {}
        c.check("A1 两条都写进去",
                r.status_code == 200 and d.get("count") == 2,
                (r.status_code, d.get("count"), d.get("error")))
        got = [(t.get("title"), t.get("date")) for t in list_todos()]
        c.check("A1-bis 库里两条都在",
                ("图书馆", D1) in got and ("健身房", D2) in got, got)

        r2 = cli.post("/api/todos/items_add", json={
            "session_id": "t119b", "from_card": True,
            "items": [
                {"title": "图书馆", "date": D1, "start": "10:00", "end": "11:00"},
                {"title": "健身房", "date": D2},
            ]})
        c.check("A2 一条缺时间 → 整批拒，不写半批",
                r2.status_code == 400, (r2.status_code, (r2.json() or {}).get("error")))

    # ------------------------------------------------------------ R 回归
    title("R. 回归：单件多卡与 schema")
    with sandbox(), pin_now(9, 0):
        from app.modules import planner as P
        from app.agent.engine import AgentEngine

        class Fake2:
            def __init__(self):
                self.n = 0
                self.last_usage = None

            async def chat(self, messages, tools=None, tool_choice="auto",
                           override=None, max_tokens=None):
                self.n += 1
                if self.n == 1:
                    return {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "c1", "type": "function", "function": {
                            "name": "propose_todo_tool",
                            "arguments": json.dumps({"title": "图书馆", "date": D1,
                                                     "start": "10:00", "end": "11:00"})}},
                        {"id": "c2", "type": "function", "function": {
                            "name": "propose_todo_tool",
                            "arguments": json.dumps({"title": "健身房", "date": D2,
                                                     "start": "14:00", "end": "15:00"})}},
                    ]}
                return {"role": "assistant", "content": "done"}

        eng = AgentEngine(llm=Fake2(),
                          tools={"propose_todo_tool": P.propose_todo_tool_tool()},
                          system_prompt="s", session_id="t119r")
        r = asyncio.run(eng.run("加两个"))
        c.check("R1 同一工具两次仍留两张（A7 没改旧行为）",
                len(r.get("options") or []) == 2, len(r.get("options") or []))

        schema = P.propose_todos_batch_tool_tool().parameters
        c.check("R2 items 是真数组，不是 JSON 字符串",
                schema["properties"]["items"]["type"] == "array", schema)
        c.check("R3 工具已挂进 planner 工具箱",
                "propose_todos_batch" in P.build_tools(), list(P.build_tools())[-4:])
        c.check("R4 也挂进了跨模块排程池",
                "propose_todos_batch" in P.build_scheduling_tools(),
                list(P.build_scheduling_tools()))

    print(c.summary("A7 一句话多件不同的事 → 一张批量卡"))
    return c


if __name__ == "__main__":
    main()
