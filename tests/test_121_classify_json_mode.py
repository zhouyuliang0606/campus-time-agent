# -*- coding: utf-8 -*-
"""A5 护栏：判定层用 JSON mode，且不把老桩/不支持的地址搞崩。

背景：判定层原来只靠 `re.search(r"\\{[^{}]*\\}")` 从模型回话里抠 JSON，
嵌套/多余花括号就静默丢结果。改成 `response_format={"type":"json_object"}` 后：
  · 真客户端 `DeepSeekClient` 把它放进请求体；
  · 网关只对**签名里有它**的客户端才传（全仓几十个旧测试桩不会被硬塞 TypeError）；
  · 上游不认（部分学生自带地址）→ 关掉它，退回老路再问一次；auth/超时/限流不重试。

本批四组：
  P 请求体：真客户端收到 response_format；老桩不被硬塞；
  C 判定层：JSON mode 真的用上、结果能解析；
  F 回退：上游拒绝 response_format → 第二次不带它、结果照样出；
  S 源码：三处接线都在（client / gateway / intent）。
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, sandbox, title  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVR = {"api_key": "test-key", "model": "test-model",
       "base_url": "https://api.example.com"}
JSON_REPLY = ('{"module":"planner","intent":"add_todo","title":"游泳",'
              '"minutes":0,"day_hint":"","date":"","start":"","end":"",'
              '"confidence":0.9}')


class RecClient:
    """记录每次收到的 response_format；可选：带它来就抛 upstream。"""

    def __init__(self, reply=JSON_REPLY, fail_with_rf=False):
        self.seen = []
        self.reply = reply
        self.fail_with_rf = fail_with_rf
        self.last_usage = None
        self.last_model = "fake"

    async def chat(self, messages, tools=None, tool_choice="auto", override=None,
                   max_tokens=None, response_format=None):
        from app.llm.client import LLMError
        self.seen.append(response_format)
        if self.fail_with_rf and response_format is not None:
            raise LLMError("upstream rejected response_format", kind="upstream")
        return {"role": "assistant", "content": self.reply}


class OldClient:
    """旧签名桩：没有 response_format。网关不许硬塞。"""

    def __init__(self):
        self.called = 0
        self.last_usage = None
        self.last_model = "old"

    async def chat(self, messages, tools=None, tool_choice="auto", override=None,
                   max_tokens=None):
        self.called += 1
        return {"role": "assistant", "content": "ok"}


def main():
    c = Checker()

    # ------------------------------------------------------------ P 请求体
    title("P. 请求体：真客户端带、旧桩不硬塞")
    with sandbox():
        from app.llm.gateway import ModelGateway
        rec = RecClient()
        gw = ModelGateway(client=rec)
        msg = asyncio.run(gw.chat([{"role": "user", "content": "hi"}],
                                  response_format={"type": "json_object"}))
        c.check("P1 网关把 response_format 透传给真客户端",
                rec.seen == [{"type": "json_object"}], rec.seen)
        c.check("P2 回包照常返回", (msg or {}).get("content") == JSON_REPLY)

        old = OldClient()
        gw2 = ModelGateway(client=old)
        msg2 = asyncio.run(gw2.chat([{"role": "user", "content": "hi"}],
                                    response_format={"type": "json_object"}))
        c.check("P3 旧签名桩不被硬塞（不 TypeError，调用照常）",
                old.called == 1 and (msg2 or {}).get("content") == "ok",
                (old.called, msg2))

    # ------------------------------------------------------------ C 判定层
    title("C. 判定层：JSON mode 真用上、结果能解析")
    with sandbox():
        import app.agent.intent as I
        I._JSON_MODE_BROKEN = False
        rec = RecClient()
        got = asyncio.run(I.classify_with_llm("我想去游泳", override=OVR, client=rec))
        c.check("C1 判定层请求里带了 JSON mode",
                rec.seen and rec.seen[0] == {"type": "json_object"}, rec.seen)
        c.check("C2 纯 JSON 回包能解析出意图",
                bool(got) and got.get("intent") == "add_todo" and got.get("source") == "llm",
                got)

    # ------------------------------------------------------------ F 回退
    title("F. 回退：上游不认 response_format")
    with sandbox():
        import app.agent.intent as I
        I._JSON_MODE_BROKEN = False
        rec = RecClient(fail_with_rf=True)
        got = asyncio.run(I.classify_with_llm("我想去游泳", override=OVR, client=rec))
        c.check("F1 第一次带、第二次不带（自动回退）",
                len(rec.seen) == 2 and rec.seen[0] == {"type": "json_object"}
                and rec.seen[1] is None, rec.seen)
        c.check("F2 回退后结果照样出",
                bool(got) and got.get("intent") == "add_todo", got)
        c.check("F3 进程级记住，下次不再先撞一次",
                I._JSON_MODE_BROKEN is True, I._JSON_MODE_BROKEN)
        I._JSON_MODE_BROKEN = False

    # ------------------------------------------------------------ S 源码
    title("S. 源码：三处接线都在")
    client_src = open(os.path.join(ROOT, "app", "llm", "client.py"), encoding="utf-8").read()
    gateway_src = open(os.path.join(ROOT, "app", "llm", "gateway.py"), encoding="utf-8").read()
    intent_src = open(os.path.join(ROOT, "app", "agent", "intent.py"), encoding="utf-8").read()
    c.check("S1 真客户端把 response_format 放进请求体",
            'payload["response_format"] = response_format' in client_src)
    c.check("S2 网关按签名判断，不硬塞老桩",
            "def _accepts_kwarg" in gateway_src
            and '_accepts_kwarg(client.chat, "response_format")' in gateway_src)
    c.check("S3 判定层传的是 rf（坏过一次就 None）",
            "response_format=rf" in intent_src and "_JSON_MODE_BROKEN" in intent_src)

    print(c.summary("A5 分类层 JSON mode"))
    return c


if __name__ == "__main__":
    main()
