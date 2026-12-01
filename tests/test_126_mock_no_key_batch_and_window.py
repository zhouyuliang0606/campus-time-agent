# -*- coding: utf-8 -*-
"""#129：无 Key 的 Mock 也要能演批量卡、按「早上/下午/晚上」窗口起手。

现场（用户 2026-12-01）：
  · 无 Key 时 Mock 不认 `propose_todos_batch`：「一句话两件事」只摊一组候选；
  · Mock 不认「周六」：只按今天+0/1/2 找，候选落到周三；
  · 「早上」仍从 DAY_START 07:00 起手，和 B8 真实路径的 08:00 不一致。

本批四组：
  B 拆分：`_mock_batch_items` 只认「一个…一个…/分别/两段带日期」，改期/删除不误判；
  C 批量卡：Mock 真出一张 `todo_add_batch`（2 条、日期落在周六/周日）；
  W 窗口：早上候选 start >= 08:00、end <= 12:00；具体日子不再落到今天+0/1/2；
  S 单件：一句话一件事仍走原来的候选流，不误出批量卡。
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, sandbox, title, wipe_todos, write_timetable  # noqa: E402

from app.modules import planner as P  # noqa: E402

SAT = P._pick_date("周六")
SUN = P._pick_date("周日")
COURSE = [{"day": 1, "start": "08:00", "end": "09:40", "course": "高数", "location": "A"}]


def batch_titles(r):
    opts = r.get("options") or []
    if not opts or opts[0].get("kind") != "todo_add_batch":
        return []
    return [(i.get("title"), i.get("date"), i.get("start"), i.get("end"))
            for i in (opts[0].get("items") or [])]


def batch_b_split():
    c = Checker()
    title("B. 拆分：只认稳定说法，改期/删除不误判")
    c.check("B1 「一个…一个…」拆成两件",
            len(P._mock_batch_items(
                "帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房")) == 2)
    c.check("B2 「分别加个健身和游泳」拆成两件，标题不留「加」",
            [i["title"] for i in P._mock_batch_items("分别加个健身和游泳")]
            == ["健身", "游泳"])
    c.check("B3 改期句不误判（「挪到周五，然后提醒我」）",
            P._mock_batch_items("把健身挪到周五，然后提醒我") == [])
    c.check("B4 删除句不误判（「还有明天那个也删了」）",
            P._mock_batch_items("还有明天那个也删了") == [])
    c.check("B5 单件不误判（「帮我加个游泳」）",
            P._mock_batch_items("帮我加个游泳") == [])
    return c.summary("B 批（拆分）")


def batch_c_card():
    c = Checker()
    title("C. 批量卡：无 Key 时 Mock 真出 todo_add_batch")
    with sandbox():
        write_timetable(COURSE)
        wipe_todos()
        r = P.mock_planner(
            "帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房", [], "warm")
        got = batch_titles(r)
        c.check("C1 出一张批量卡，两条都在",
                len(got) == 2, str(got))
        c.check("C2 日期分别落在下一个周六 / 周日（不再落到周三）",
                [x[1] for x in got] == [SAT, SUN], str([x[1] for x in got]))
        c.check("C3 两条都是 08:00 起手（早上窗口）",
                all(x[2] == "08:00" for x in got), str([x[2] for x in got]))
    return c.summary("C 批（批量卡）")


def batch_w_window():
    c = Checker()
    title("W. 窗口：早上 08:00 起、具体日子只找那一天")
    with sandbox():
        write_timetable(COURSE)
        wipe_todos()
        r = P.mock_planner("周六早上去图书馆", [], "warm")
        opts = r.get("options") or []
        c.check("W1 周六早上的候选只在周六、08:00–12:00 之间",
                bool(opts) and all(o.get("date") == SAT for o in opts)
                and all(o.get("start") >= "08:00" and o.get("end") <= "12:00"
                        for o in opts),
                str([(o.get("date"), o.get("start"), o.get("end")) for o in opts]))
        r2 = P.mock_planner("周六加个健身", [], "warm")
        opts2 = r2.get("options") or []
        c.check("W2 没说时段也按 08:00 起手（不是 07:00）",
                bool(opts2) and all(o.get("start") >= "08:00" for o in opts2),
                str([o.get("start") for o in opts2]))
    return c.summary("W 批（窗口）")


def batch_s_single():
    c = Checker()
    title("S. 单件：仍走原来的候选流")
    with sandbox():
        write_timetable(COURSE)
        wipe_todos()
        r = P.mock_planner("帮我加个游泳", [], "warm")
        opts = r.get("options") or []
        c.check("S1 不误出批量卡，候选非空",
                bool(opts) and all(o.get("kind") != "todo_add_batch" for o in opts),
                str([o.get("kind") for o in opts]))
        r2 = P.mock_planner("分别加个健身和游泳", [], "warm")
        c.check("S2 拆得出但没日子 → 如实要日期，不硬出空卡",
                not (r2.get("options") or [])
                and "还没定下日子" in (r2.get("answer") or ""),
                (r2.get("answer") or "")[:60])
    return c.summary("S 批（单件）")


def main():
    code = 0
    ran = 0
    for label, fn in (("B 批（拆分）", batch_b_split),
                      ("C 批（批量卡）", batch_c_card),
                      ("W 批（窗口）", batch_w_window),
                      ("S 批（单件）", batch_s_single)):
        ran += 1
        try:
            rc = fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"  \u274c {label} 崩了：{type(e).__name__}: {e}")
            rc = 1
        code = code or rc
    assert ran == 4, f"只跑了 {ran}/4 批"
    print("\n退出码：", code)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
