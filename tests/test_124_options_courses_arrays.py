# -*- coding: utf-8 -*-
"""A1 护栏：`options_json` / `courses_json` 改成真数组，旧字段留一版兼容。

为什么改：模型拼"JSON 字符串套 JSON"最容易转义错一个引号，卡就静默消失。
schema 里直接给 `array<object>`，引擎同时认新数组和旧字符串；两个都给时新字段优先。

本批三组：
  T 工具级：新数组 / 旧字符串 / 两者同给（新优先）/ 坏输入；
  E 引擎级：两种形状都能变成 options（候选卡 / 课表修改卡）；
  S schema：新字段是数组、旧字段还在（兼容一版）。
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, sandbox, title  # noqa: E402

COURSES = [{"day": 1, "start": "08:00", "end": "09:40",
            "course": "高数", "location": "A301"}]
OPTIONS = [{"title": "复习高数", "date": "2030-01-01",
            "start": "19:00", "end": "20:30"}]


class Script:
    def __init__(self, script):
        self.script = script
        self.n = 0
        self.last_usage = None
        self.last_model = "script"

    async def chat(self, messages, tools=None, tool_choice="auto", override=None,
                   max_tokens=None, response_format=None):
        i = min(self.n, len(self.script) - 1)
        self.n += 1
        return self.script[i]


def call(name, args):
    return {"id": "c1", "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def main():
    c = Checker()

    # ------------------------------------------------------------ T 工具级
    title("T. 工具级：新数组 / 旧字符串 / 新优先")
    with sandbox():
        from app.modules import planner as P

        c.check("T1 propose_slots(options=数组) 可用",
                P.propose_slots(options=OPTIONS) == "已向前端展示 1 个候选时间段，等学生确认。",
                P.propose_slots(options=OPTIONS))
        c.check("T1-bis propose_slots(options_json=旧字符串) 仍可用",
                P.propose_slots(options_json=json.dumps(OPTIONS, ensure_ascii=False))
                == "已向前端展示 1 个候选时间段，等学生确认。")
        c.check("T1-ter 两者同给时以 options 为准",
                P.propose_slots(options=OPTIONS,
                                options_json=json.dumps(OPTIONS + OPTIONS, ensure_ascii=False))
                == "已向前端展示 1 个候选时间段，等学生确认。")

        c.check("T2 propose_timetable_change(courses=数组) 可用",
                "共 1 门课" in P.propose_timetable_change(courses=COURSES),
                P.propose_timetable_change(courses=COURSES))
        c.check("T2-bis 旧 courses_json 仍可用",
                "共 1 门课" in P.propose_timetable_change(
                    courses_json=json.dumps(COURSES, ensure_ascii=False)))
        c.check("T2-ter 两者同给时以 courses 为准",
                "共 1 门课" in P.propose_timetable_change(
                    courses=COURSES, courses_json=json.dumps(COURSES + COURSES, ensure_ascii=False)))

        c.check("T3 坏输入照旧给一句人话（不是崩）",
                "格式不对" in P.propose_slots(options="not-json")
                and "格式不对" in P.propose_timetable_change(courses_json="not-json"))

    # ------------------------------------------------------------ E 引擎级
    title("E. 引擎级：新数组 / 旧字符串都变成 options")
    with sandbox():
        from app.modules import planner as P
        from app.agent.engine import AgentEngine

        for label, args in (
            ("E1 候选卡（新数组）", {"options": OPTIONS}),
            ("E2 候选卡（旧字符串）", {"options_json": json.dumps(OPTIONS, ensure_ascii=False)}),
        ):
            script = Script([
                {"role": "assistant", "content": "", "tool_calls": [call("propose_slots", args)]},
                {"role": "assistant", "content": "done"},
            ])
            eng = AgentEngine(llm=script, tools={"propose_slots": P.build_tools()["propose_slots"]},
                              system_prompt="s", session_id="a1-" + label)
            r = asyncio.run(eng.run("go"))
            opts = r.get("options") or []
            c.check(f"{label} → 1 张候选、kind=todo_add、weekday/minutes 补齐",
                    len(opts) == 1 and opts[0].get("kind") == "todo_add"
                    and opts[0].get("weekday") and opts[0].get("minutes") == 90,
                    opts)

        for label, args in (
            ("E3 课表卡（新数组）", {"courses": COURSES, "change_summary": "加高数"}),
            ("E4 课表卡（旧字符串）", {"courses_json": json.dumps(COURSES, ensure_ascii=False)}),
        ):
            script = Script([
                {"role": "assistant", "content": "", "tool_calls": [call("propose_timetable_change", args)]},
                {"role": "assistant", "content": "done"},
            ])
            eng = AgentEngine(
                llm=script,
                tools={"propose_timetable_change": P.build_tools()["propose_timetable_change"]},
                system_prompt="s", session_id="a1-" + label)
            r = asyncio.run(eng.run("go"))
            opts = r.get("options") or []
            c.check(f"{label} → 1 张 timetable_change、1 门课",
                    len(opts) == 1 and opts[0].get("kind") == "timetable_change"
                    and len(opts[0].get("courses") or []) == 1, opts)

    # ------------------------------------------------------------ S schema
    title("S. schema：新字段是数组、旧字段还在")
    with sandbox():
        from app.modules import planner as P
        ps = P.build_tools()["propose_slots"].parameters["properties"]
        tc = P.build_tools()["propose_timetable_change"].parameters["properties"]
        c.check("S1 propose_slots.options 是数组",
                ps.get("options", {}).get("type") == "array", ps.get("options"))
        c.check("S1-bis 旧 options_json 还在（兼容一版）",
                ps.get("options_json", {}).get("type") == "string")
        c.check("S2 propose_timetable_change.courses 是数组",
                tc.get("courses", {}).get("type") == "array", tc.get("courses"))
        c.check("S2-bis 旧 courses_json 还在（兼容一版）",
                tc.get("courses_json", {}).get("type") == "string")

    print(c.summary("A1 options/courses 真数组"))
    return c


if __name__ == "__main__":
    main()
