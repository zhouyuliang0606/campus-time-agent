# -*- coding: utf-8 -*-
"""B8 护栏：「早上」的起手从 07:00 调到 08:00。

用户原话（2026-11-30）里的「周六早上」原来会被排到 07:00 去图书馆——
帮他排了，但帮得挺糟（图书馆也未必开门）。本批只钉这一档，下午/晚上不动。
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, pin_now, sandbox, title, write_timetable  # noqa: E402

D = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()


def main():
    c = Checker()
    with sandbox(), pin_now(7, 0):
        from app.modules import planner as P
        write_timetable([])

        c.check("B8-1 `_prefer_window('早上')` = 08:00~12:00",
                P._prefer_window("早上") == (8 * 60, 12 * 60), P._prefer_window("早上"))
        c.check("B8-2 「上午」同一档",
                P._prefer_window("上午") == (8 * 60, 12 * 60), P._prefer_window("上午"))

        slot = P.pick_free_slot(D, "早上")
        c.check("B8-3 空表下「早上」起手不早于 08:00",
                bool(slot) and slot.get("start") >= "08:00", slot)

        slot2 = P.pick_free_slot(D, "下午")
        c.check("B8-4 「下午」不受影响（仍按原来的 12:00 起手）",
                bool(slot2) and slot2.get("start") >= "12:00", slot2)

    print(c.summary("B8 早上时段 08:00 起"))
    return c


if __name__ == "__main__":
    main()
