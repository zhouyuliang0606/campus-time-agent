# -*- coding: utf-8 -*-
"""A4 护栏：引擎的重复调用跳过 + 工具结果 4k 截断。

为什么要有：
  · 模型偶尔会原地打转：同一工具、同一参数连调两三次，白烧 token、白等；
  · 工具结果可能是一整周课表 / 几十条待办，整段回灌既贵又容易把关键句挤掉。

两条都只动**模型看到的那一份**：提案（`__proposal__`）在截断前先解析，
卡片不会因为尾巴被切而消失；工具函数本身照常拿到完整结果。

本批四组：
  D 去重：同一轮/跨轮同参数第二次跳过；第一次是可重试错误时允许再试一次；
  T 截断：超 4k 只留头尾、中间写明截断；
  P 提案：超长提案先解析成 options，再截断给模型；
  R 回归：不同参数不误杀；正常短结果原样。
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, sandbox, title  # noqa: E402

from app.agent.tools import Tool  # noqa: E402


class Script:
    """按剧本回消息；记下每次调用时模型看到的 messages。"""

    def __init__(self, script):
        self.script = script
        self.n = 0
        self.seen = []
        self.last_usage = None
        self.last_model = "script"

    async def chat(self, messages, tools=None, tool_choice="auto", override=None,
                   max_tokens=None, response_format=None):
        self.seen.append([dict(m) for m in messages])
        i = min(self.n, len(self.script) - 1)
        self.n += 1
        return self.script[i]


def call(cid, name, args):
    return {"id": cid, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def tool(name, fn):
    return Tool(name=name, description="t",
                parameters={"type": "object", "properties": {}}, func=fn)


def last_tool_contents(script):
    """剧本最后一次调用时，模型看到的所有 tool 消息内容。"""
    return [m.get("content") or "" for m in (script.seen[-1] if script.seen else [])
            if m.get("role") == "tool"]


def main():
    c = Checker()

    # ------------------------------------------------------------ D 去重
    title("D. 去重：同参数第二次跳过；错误允许再试一次")
    with sandbox():
        from app.agent.engine import AgentEngine
        hits = {"n": 0}

        def same(**kw):
            hits["n"] += 1
            return "ok-result"

        script = Script([
            {"role": "assistant", "content": "", "tool_calls": [
                call("c1", "same_tool", {"x": 1}),
                call("c2", "same_tool", {"x": 1}),   # 同一轮、同参数
            ]},
            {"role": "assistant", "content": "done"},
        ])
        eng = AgentEngine(llm=script, tools={"same_tool": tool("same_tool", same)},
                          system_prompt="s", session_id="a4d1")
        r = asyncio.run(eng.run("go"))
        c.check("D1 同一轮同参数只执行一次", hits["n"] == 1, hits["n"])
        contents = last_tool_contents(script)
        c.check("D1-bis 第二次拿到「已跳过重复调用」",
                len(contents) == 2 and "已跳过重复调用" in contents[1], contents)
        c.check("D1-ter trace 里有「重复调用已跳过」",
                any("重复调用已跳过" in (t.get("phase") or "") for t in r["trace"]),
                [t.get("phase") for t in r["trace"]])

        # 第一次是"可重试错误" → 允许再试一次
        tries = {"n": 0}

        def flaky(**kw):
            tries["n"] += 1
            if tries["n"] == 1:
                return "调用 flaky_tool 时参数不对：bad"
            return "ok-after-retry"

        script2 = Script([
            {"role": "assistant", "content": "", "tool_calls": [call("c1", "flaky_tool", {"x": 1})]},
            {"role": "assistant", "content": "", "tool_calls": [call("c2", "flaky_tool", {"x": 1})]},
            {"role": "assistant", "content": "done"},
        ])
        eng2 = AgentEngine(llm=script2, tools={"flaky_tool": tool("flaky_tool", flaky)},
                           system_prompt="s", session_id="a4d2")
        asyncio.run(eng2.run("go"))
        c.check("D2 第一次是可重试错误 → 第二次照常执行",
                tries["n"] == 2, tries["n"])

        # 第一次成功、第二次相同 → 跳过
        script3 = Script([
            {"role": "assistant", "content": "", "tool_calls": [call("c1", "same_tool", {"x": 9})]},
            {"role": "assistant", "content": "", "tool_calls": [call("c2", "same_tool", {"x": 9})]},
            {"role": "assistant", "content": "done"},
        ])
        hits["n"] = 0
        eng3 = AgentEngine(llm=script3, tools={"same_tool": tool("same_tool", same)},
                           system_prompt="s", session_id="a4d3")
        asyncio.run(eng3.run("go"))
        c.check("D3 第一次成功后，第二次同参数跳过", hits["n"] == 1, hits["n"])

    # ------------------------------------------------------------ T 截断
    title("T. 截断：超 4k 只留头尾")
    with sandbox():
        from app.agent.engine import AgentEngine

        def big(**kw):
            return "HEAD" + ("x" * 10000) + "TAIL"

        script = Script([
            {"role": "assistant", "content": "", "tool_calls": [call("c1", "big_tool", {})]},
            {"role": "assistant", "content": "done"},
        ])
        eng = AgentEngine(llm=script, tools={"big_tool": tool("big_tool", big)},
                          system_prompt="s", session_id="a4t")
        asyncio.run(eng.run("go"))
        got = last_tool_contents(script)[0]
        c.check("T1 模型看到的结果不超过 4.1k", len(got) <= 4100, len(got))
        c.check("T1-bis 头尾都在、中间写明截断",
                got.startswith("HEAD") and got.endswith("TAIL") and "已截断" in got,
                (got[:10], got[-10:], "已截断" in got))

    # ------------------------------------------------------------ P 提案
    title("P. 提案：先解析再截断，卡片不丢")
    with sandbox():
        from app.agent.engine import AgentEngine

        def prop_big(**kw):
            return json.dumps({
                "pad": "y" * 10000,
                "__proposal__": {"kind": "todo_add", "title": "游泳",
                                 "date": "2030-01-01", "start": "10:00",
                                 "end": "11:00"},
            }, ensure_ascii=False)

        script = Script([
            {"role": "assistant", "content": "", "tool_calls": [call("c1", "prop_tool", {})]},
            {"role": "assistant", "content": "done"},
        ])
        eng = AgentEngine(llm=script, tools={"prop_tool": tool("prop_tool", prop_big)},
                          system_prompt="s", session_id="a4p")
        r = asyncio.run(eng.run("go"))
        opts = r.get("options") or []
        c.check("P1 超长提案仍被解析成 options",
                len(opts) == 1 and opts[0].get("kind") == "todo_add", opts)
        got = last_tool_contents(script)[0]
        c.check("P1-bis 模型看到的那份仍被截断", len(got) <= 4100 and "已截断" in got, len(got))

    # ------------------------------------------------------------ R 回归
    title("R. 回归：不同参数不误杀、短结果原样")
    with sandbox():
        from app.agent.engine import AgentEngine
        seen = []

        def echo(**kw):
            seen.append(kw)
            return f"echo:{kw}"

        script = Script([
            {"role": "assistant", "content": "", "tool_calls": [
                call("c1", "echo_tool", {"x": 1}),
                call("c2", "echo_tool", {"x": 2}),   # 参数不同 → 两次都执行
            ]},
            {"role": "assistant", "content": "done"},
        ])
        eng = AgentEngine(llm=script, tools={"echo_tool": tool("echo_tool", echo)},
                          system_prompt="s", session_id="a4r")
        asyncio.run(eng.run("go"))
        c.check("R1 参数不同 → 两次都执行", len(seen) == 2, seen)
        contents = last_tool_contents(script)
        c.check("R2 短结果原样回灌（没有截断标记）",
                len(contents) == 2 and all("已截断" not in x for x in contents), contents)

    print(c.summary("A4 引擎去重与结果截断"))
    return c


if __name__ == "__main__":
    main()
