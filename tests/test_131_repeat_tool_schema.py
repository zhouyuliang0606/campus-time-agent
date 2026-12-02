# -*- coding: utf-8 -*-
"""#131：重复待办回到模型工具里——「每天背30个单词」不再只说"只能安排一天"。

现场：确定性分支一直支持 daily/weekly，但模型能调的 `propose_todo_tool` 入参没有 repeat、
描述里还写着「本工具不支持重复」。Agent 模式下这句就落到模型手里，它只能如实说做不到。

五批：
  A 单件工具：每天 → repeat=daily + 锚点今天；每周几 → weekly + 星期几对得上；普通事不误标。
  B 批量工具：一件 daily、一件 weekly，各自带档不串。
  C 护栏：每月/每年仍明确拒绝；schema 里 repeat 只认三档；描述不再说"不支持"。
  D 落库：store.add_todos_batch 与 /api/todos/items_add 都把 repeat 写进去；
           前端两个确认口都把 repeat 一起发。
  E 与删除/完成撞车：同名同日同时段的一条习惯 + 一条一次性，**不许**当成"重复的两份"
           替他挑一条（等价判据必须含重复档）。
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, make_client, sandbox, title  # noqa: E402

from app.modules import planner as P  # noqa: E402

TODAY = datetime.date.today()
TMR = TODAY + datetime.timedelta(days=1)
NEXT_WED = TODAY
while NEXT_WED.isoweekday() != 3 or NEXT_WED == TODAY:
    NEXT_WED += datetime.timedelta(days=1)


def _prop(raw):
    return json.loads(raw).get("__proposal__") or {}


def batch_a_single():
    c = Checker()
    title("A. 单件工具：每天/每周几都能出卡，普通事不误标")
    p = _prop(P.propose_todo_tool("背单词", when="每天 21:00-21:30"))
    c.check("A1 每天 → todo_add 卡、repeat=daily", p.get("kind") == "todo_add"
            and p.get("repeat") == "daily", p)
    c.check("A2 时段是 21:00-21:30（不砍时长）", p.get("start") == "21:00"
            and p.get("end") == "21:30", (p.get("start"), p.get("end")))
    c.check("A3 锚点是今天（没说从哪天开始）", p.get("date") == TODAY.isoformat(), p.get("date"))
    c.check("A4 summary 写得出来是每天", "每天" in (p.get("summary") or ""), p.get("summary"))

    p2 = _prop(P.propose_todo_tool("背单词", when="从明天开始每天 21:00-21:30"))
    c.check("A5 「从明天开始」→ 锚点明天（不是今天）", p2.get("date") == TMR.isoformat(),
            p2.get("date"))

    p3 = _prop(P.propose_todo_tool("游泳", when="每周三 19:00-20:00"))
    c.check("A6 每周三 → repeat=weekly 且日期落在周三",
            p3.get("repeat") == "weekly"
            and datetime.date.fromisoformat(p3.get("date")).isoweekday() == 3, p3)

    p4 = _prop(P.propose_todo_tool("开会", when="明天 15:00-16:00"))
    c.check("A7 普通事不误标 repeat（一次性就是一次性）", not p4.get("repeat"), p4.get("repeat"))
    return c.summary("A 批（单件）")


def batch_b_batch():
    c = Checker()
    title("B. 批量工具：两件各自带档，不串")
    card = json.loads(P.propose_todos_batch([
        {"title": "背单词", "when": "每天 21:00-21:30"},
        {"title": "游泳", "when": "每周三 19:00-20:00"},
    ])).get("__proposal__") or {}
    items = card.get("items") or []
    c.check("B1 批量卡 2 条", card.get("kind") == "todo_add_batch" and len(items) == 2, len(items))
    c.check("B2 一件 daily、一件 weekly", [i.get("repeat") for i in items] == ["daily", "weekly"],
            [i.get("repeat") for i in items])
    c.check("B3 两件的时间和标题都在", items[0].get("title") == "背单词"
            and items[0].get("start") == "21:00" and items[1].get("title") == "游泳",
            [(i.get("title"), i.get("start")) for i in items])
    return c.summary("B 批（批量）")


def batch_c_schema():
    c = Checker()
    title("C. 护栏：每月仍拒绝；schema 只认三档；描述改口")
    r = json.loads(P.propose_todo_tool("交房租", when="每月1号 09:00-09:30"))
    c.check("C1 每月仍明确拒绝（不假装成一次性）", "error" in r, str(r)[:80])

    t = P.propose_todo_tool_tool()
    props = (t.parameters or {}).get("properties") or {}
    c.check("C2 单件 schema 有 repeat 三档", (props.get("repeat") or {}).get("enum")
            == ["", "daily", "weekly"], props.get("repeat"))
    c.check("C3 描述不再写「不支持重复」", "不支持重复" not in t.description)

    bt = P.propose_todos_batch_tool_tool()
    ip = (((bt.parameters or {}).get("properties") or {}).get("items") or {}).get("items") or {}
    c.check("C4 批量 items 也有 repeat 三档",
            ((ip.get("properties") or {}).get("repeat") or {}).get("enum") == ["", "daily", "weekly"])

    st = P.propose_todo_slots_tool_tool()
    c.check("C5 候选卡工具描述也说明支持每天/每周",
            "每天" in st.description and "每周" in st.description)
    return c.summary("C 批（schema）")


def batch_d_write():
    c = Checker()
    title("D. 落库与前端：repeat 一路不被丢")
    from app.store import add_todos_batch
    with sandbox():
        rows = [
            {"title": "背单词", "date": TODAY.isoformat(), "start": "21:00", "end": "21:30",
             "repeat": "daily"},
            {"title": "游泳", "date": NEXT_WED.isoformat(), "start": "19:00", "end": "20:00",
             "repeat": "weekly"},
        ]
        added, skipped = add_todos_batch(rows)
        daily = [x for x in added if x.get("title") == "背单词"]
        weekly = [x for x in added if x.get("title") == "游泳"]
        c.check("D1 daily 落一条、带 done_dates", len(daily) == 1
                and daily[0].get("repeat") == "daily" and daily[0].get("done_dates") == [])
        c.check("D2 weekly 落一条、带 weekday=3", len(weekly) == 1
                and weekly[0].get("repeat") == "weekly" and weekly[0].get("weekday") == 3)

        cli = make_client()
        r = cli.post("/api/todos/items_add", json={"items": [
            {"title": "晨跑", "date": TMR.isoformat(), "start": "07:00", "end": "07:30",
             "repeat": "daily"},
        ]})
        back = cli.get("/api/todos").json().get("todos") or []
        got = [x for x in back if x.get("title") == "晨跑"]
        c.check("D3 /api/todos/items_add 也把 repeat 写进去", r.status_code == 200
                and len(got) == 1 and got[0].get("repeat") == "daily"
                and "done_dates" in got[0], r.text[:80])

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sh = open(os.path.join(root, "app", "static", "student.html"), encoding="utf-8").read()
    c.check("D4 单件卡确认时带 repeat", 'repeat: card.repeat || ""' in sh)
    c.check("D5 材料/批量卡勾选时带 repeat", 'repeat: it.repeat || ""' in sh)
    cf = open(os.path.join(root, "app", "static", "confirm.html"), encoding="utf-8").read()
    c.check("D6 确认页把每天/每周显出来（不让学生 surprise）",
            "🔁 每天" in cf and "🔁 每周" in cf)
    main_src = open(os.path.join(root, "app", "main.py"), encoding="utf-8").read()
    seg = main_src.split("async def todo_items_add")[1].split("async def ", 1)[0]
    c.check("D7 items_add 把每行的 repeat 收进 clean", '"repeat": rep' in seg
            and "REPEAT_DAILY" in seg)
    return c.summary("D 批（落库/前端）")


def batch_e_collision():
    c = Checker()
    title("E. 与删除撞车：习惯 + 一次性同名同日同时段，不许当成“重复的两份”")
    with sandbox():
        from app.store import add_todo
        today = TODAY.isoformat()
        add_todo("背单词", today, "21:00", "21:30", repeat="daily")
        add_todo("背单词", today, "21:00", "21:30")
        r = P.resolve_todo_remove("删掉背单词")
        c.check("E1 一条习惯 + 一条一次性 → 必须问“哪一条”（many），不许替他挑",
                r.get("status") == "many", str(r.get("status")))
        dup = P._one_per_group(P.list_todos())
        c.check("E4 「每个删一个」不把习惯和一次性算成重复",
                not [x for x in dup if x.get("title") == "背单词"],
                [x.get("title") for x in dup])

    with sandbox():
        from app.store import add_todo
        today = TODAY.isoformat()
        add_todo("交电费", today, "09:00", "09:30")
        add_todo("交电费", today, "09:00", "09:30")
        r = P.resolve_todo_remove("删掉交电费")
        c.check("E2 两条真·一模一样的一次性 → 仍可直接出卡（等价判据没被改宽）",
                r.get("status") == "ok", str(r.get("status")))

    with sandbox():
        from app.store import add_todo
        today = TODAY.isoformat()
        add_todo("晨跑", today, "07:00", "07:30", repeat="daily")
        add_todo("晨跑", today, "07:00", "07:30", repeat="daily")
        r = P.resolve_todo_remove("删掉晨跑")
        c.check("E3 两条一样的每天习惯 → 删哪条都一样，仍可直接出卡",
                r.get("status") == "ok", str(r.get("status")))
    return c.summary("E 批（删除撞车）")


def main():
    code = 0
    ran = 0
    for label, fn in (("A 批（单件）", batch_a_single),
                      ("B 批（批量）", batch_b_batch),
                      ("C 批（schema）", batch_c_schema),
                      ("D 批（落库/前端）", batch_d_write),
                      ("E 批（删除撞车）", batch_e_collision)):
        ran += 1
        try:
            rc = fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"  \u274c {label} 崩了：{type(e).__name__}: {e}")
            rc = 1
        code = code or rc
    assert ran == 5, f"只跑了 {ran}/5 批"
    print("\n退出码：", code)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
