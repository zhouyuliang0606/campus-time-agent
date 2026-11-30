# -*- coding: utf-8 -*-
"""A2 护栏：提案类工具的 schema 硬约束（enum / min-max / pattern / 不许额外字段）。

为什么要有：工具参数原来只靠描述里的散文（"op=remove/add/update""day 1~7"）。
模型对**枚举/范围/正则**的服从度远高于散文；写进 schema 后，错参数在入口
就少一大类。本批只覆盖提案类工具，不动查询类（它们的参数本来就宽）。

本批三组：
  P 提案工具：一律 additionalProperties=false；
  C 课表工具：op 枚举、day 1~7、钟点 pattern；
  T 待办工具：改期 op 枚举、新钟点 pattern；批量卡 items 是数组且带约束。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, sandbox, title  # noqa: E402

PROPOSALS = ("propose_slots", "propose_clear_timetable", "propose_timetable_change",
             "propose_course_change", "propose_todo_mode_tool", "propose_todo_tool",
             "propose_todo_slots_tool", "propose_todo_done", "propose_todo_remove",
             "propose_todo_change", "propose_todos_batch")
HHMM = r"^\d{2}:\d{2}$"
ISO = r"^\d{4}-\d{2}-\d{2}$"


def main():
    c = Checker()

    with sandbox():
        from app.modules import planner as P
        tools = {}
        tools.update(P.build_tools())
        tools.update(P.build_scheduling_tools())

        title("P. 提案工具：一律不许额外字段")
        for name in PROPOSALS:
            t = tools.get(name)
            params = (t.parameters if t else {}) or {}
            c.check(f"P-{name} 在工具箱里且 additionalProperties=false",
                    t is not None and params.get("additionalProperties") is False,
                    (bool(t), params.get("additionalProperties")))

        title("C. 课表工具：枚举 / 范围 / 钟点 pattern")
        cc = tools["propose_course_change"].parameters
        props = cc.get("properties") or {}
        c.check("C1 op 是 remove/add/update 枚举",
                props.get("op", {}).get("enum") == ["remove", "add", "update"],
                props.get("op"))
        c.check("C2 day 是 1~7 的整数",
                props.get("day", {}).get("minimum") == 1
                and props.get("day", {}).get("maximum") == 7,
                props.get("day"))
        c.check("C3 start/new_start/new_end 都带 HH:MM pattern",
                all(props.get(k, {}).get("pattern") == HHMM
                    for k in ("start", "new_start", "new_end")),
                {k: props.get(k, {}).get("pattern") for k in ("start", "new_start", "new_end")})

        title("T. 待办工具：改期枚举 / 新钟点 pattern / 批量卡数组")
        ch = tools["propose_todo_change"].parameters
        chp = ch.get("properties") or {}
        c.check("T1 改期 op 只有 retime",
                chp.get("op", {}).get("enum") == ["retime"], chp.get("op"))
        c.check("T2 new_start/new_end 带 HH:MM pattern",
                all(chp.get(k, {}).get("pattern") == HHMM
                    for k in ("new_start", "new_end")),
                {k: chp.get(k, {}).get("pattern") for k in ("new_start", "new_end")})

        bt = tools["propose_todos_batch"].parameters
        items = (bt.get("properties") or {}).get("items") or {}
        item = items.get("items") or {}
        ip = item.get("properties") or {}
        c.check("T3 批量卡 items 是真数组、1~8 条",
                items.get("type") == "array" and items.get("minItems") == 1
                and items.get("maxItems") == 8, items)
        c.check("T4 批量卡每项 date/start/end 带 pattern",
                ip.get("date", {}).get("pattern") == ISO
                and ip.get("start", {}).get("pattern") == HHMM
                and ip.get("end", {}).get("pattern") == HHMM,
                {k: ip.get(k, {}).get("pattern") for k in ("date", "start", "end")})
        c.check("T5 批量卡每项也不许额外字段",
                item.get("additionalProperties") is False, item)

        title("S. to_schema 原样保留约束")
        schema = tools["propose_course_change"].to_schema()
        fn = schema.get("function") or {}
        c.check("S1 to_schema 没有把 enum/min/pattern 洗掉",
                (fn.get("parameters") or {}).get("properties", {})
                .get("op", {}).get("enum") == ["remove", "add", "update"],
                fn.get("parameters"))

    print(c.summary("A2 提案工具 schema 硬约束"))
    return c


if __name__ == "__main__":
    main()
