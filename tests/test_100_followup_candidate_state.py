# -*- coding: utf-8 -*-
"""#128 护栏：候选清单是**状态**，不是聊天文本。

现场（2026-11-30 真机）：系统列了两条同名「去图书馆」（08:00 / 09:00），学生回
「8点那一条」——
  · 模型那条路：它调 `propose_todo_remove(title, date, when="周六 08:00-10:00")`，
    工具只按名字+日期筛、**不看钟点**，判成"命中多条"；候选一个字节都没留下；
    模型接着说"确认条已经挂出来了"（其实没有），护栏把它换成"你再说一遍要加什么"——
    学生明明在删，听见的却是"加"。
  · 确定性那条路：`resolve_todo_remove_reply` 只认序号和名字，「8点那一条」两档都接不住。

本批四组：
  U 工具/解析器：报了钟点就按起点收窄（08:00 那条）；候选清单按钟点点名接得住；
     ambiguous 的 public_view 不再漏出 `"}`。
  E 端到端（回放真机）：第 1 轮 ambiguous → 候选落暂存、回答念清单、不谎称挂卡；
    第 2 轮「8点那一条」→ **模型一次都不调**，系统直接出 08:00 的删除卡。
  G 闸：Agent 短路的"状态"那一维改成 `_holding_choice`（卡 **或** 候选清单），
     `_any_pending` 仍只认卡（test_83 的 C 批口径不变）。
  W 接线：`_no_card_answer` 按意图给话术；引擎把 ambiguous 写成 aux option。
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, make_client, sandbox, seed_todos, title  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
CANDS = [
    {"id": "t100-a", "title": "去图书馆", "date": D, "start": "09:00", "end": "11:00"},
    {"id": "t100-b", "title": "去图书馆", "date": D, "start": "08:00", "end": "10:00"},
]


def tc(name, args, content=""):
    return {"role": "assistant", "content": content,
            "tool_calls": [{"id": "c1", "function": {
                "name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]}


def plain(text):
    return {"role": "assistant", "content": text}


def _await(coro):
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def batch_u_tools():
    c = Checker()
    title("U. 工具/解析器：报了钟点就按起点收窄")
    with sandbox():
        seed_todos([
            {"id": "t100-a", "title": "去图书馆", "date": D,
             "start": "09:00", "end": "11:00", "created_at": "2026-01-01 00:00:00"},
            {"id": "t100-b", "title": "去图书馆", "date": D,
             "start": "08:00", "end": "10:00", "created_at": "2026-01-02 00:00:00"},
        ])
        from app.modules import planner as P
        from app.agent.public_view import public_view

        r = json.loads(P.propose_todo_remove_tool(title="去图书馆", date=D, when="8点"))
        prop = r.get("__proposal__") or {}
        c.check("U1 工具收到 when=8点 → 直接出 08:00 那条的提案（不再判'命中多条'）",
                prop.get("start") == "08:00" and prop.get("end") == "10:00",
                str((prop.get("start"), prop.get("end"))))

        r2 = json.loads(P.propose_todo_remove_tool(title="去图书馆", date=D, when=""))
        c.check("U2 没报钟点 → 照旧'命中多条'（不猜）",
                r2.get("status") == "ambiguous" and len(r2.get("candidates") or []) == 2,
                str(r2.get("status")))

        r3 = json.loads(P.propose_todo_remove_tool(title="去图书馆", date=D, when="10点"))
        c.check("U3 报了钟点但对不上 → 仍把真实候选端出来（不拿没对上的钟点判'没找到'）",
                r3.get("status") == "ambiguous" and len(r3.get("candidates") or []) == 2,
                str(r3.get("status")))

        rr = P.resolve_todo_remove_reply("8点那一条", CANDS)
        c.check("U4 对着清单回「8点那一条」→ 点名 08:00 那条",
                rr.get("status") == "ok"
                and (rr.get("proposal") or {}).get("start") == "08:00",
                str((rr.get("status"), (rr.get("proposal") or {}).get("start"))))

        dr = P.resolve_todo_done_reply("9点那一条", CANDS)
        c.check("U5 标记完成那一族同款（「9点那一条」→ 09:00）",
                dr.get("status") == "ok"
                and (dr.get("proposal") or {}).get("start") == "09:00",
                str((dr.get("status"), (dr.get("proposal") or {}).get("start"))))

        amb = json.dumps({"status": "ambiguous", "candidates": CANDS,
                          "hint": "命中不止一条，**不许猜**：原样列出来。一条都不许删。"},
                         ensure_ascii=False)
        c.check("U6 ambiguous 的 public_view 不再漏出 `\"}`：念成'命中 2 条，等你点名'",
                public_view("propose_todo_remove", amb) == "命中 2 条待办，等你点名是哪一条",
                public_view("propose_todo_remove", amb))
    return c.summary("U 批（工具/解析器）")


def batch_e_replay():
    c = Checker()
    title("E. 端到端回放：列两条 → 「8点那一条」→ 模型零调用、出 08:00 的卡")
    with sandbox():
        import app.main as M
        from app.agent.engine import AgentEngine

        seed_todos([
            {"id": "t100-a", "title": "去图书馆", "date": D,
             "start": "09:00", "end": "11:00", "created_at": "2026-01-01 00:00:00"},
            {"id": "t100-b", "title": "去图书馆", "date": D,
             "start": "08:00", "end": "10:00", "created_at": "2026-01-02 00:00:00"},
        ])
        cli = make_client()
        sid = "t100-replay"

        def chat(script, msg):
            it = iter(script)
            calls = {"n": 0}

            async def fake_ask(self, messages):
                calls["n"] += 1
                try:
                    return next(it)
                except StopIteration:
                    return plain("（脚本用完了）")

            async def fake_classify(*a, **k):
                return None

            def key_ok(*a, **k):
                return {"api_key": "test-key", "base_url": "http://x", "model": "m"}

            saved = (AgentEngine._ask, M.classify, M.get_llm_config)
            AgentEngine._ask, M.classify, M.get_llm_config = fake_ask, fake_classify, key_ok
            try:
                resp = cli.post("/api/chat", json={
                    "message": msg, "module": "planner",
                    "agent_mode": True, "session_id": sid,
                })
                return resp.json() or {}, calls["n"]
            finally:
                AgentEngine._ask, M.classify, M.get_llm_config = saved

        d1, n1 = chat([
            tc("propose_todo_remove", {"title": "去图书馆", "date": D}),
            plain(f"周六有两条去图书馆。确认条已经挂出来了，点【确认删除】就删 8 点那条。"),
        ], "删掉去图书馆的待办")

        ans1 = d1.get("answer") or ""
        opts1 = d1.get("options") or []
        aux = [o for o in opts1 if o.get("kind") == "todo_remove_candidates"]
        c.check("E1 第 1 轮：模型被叫过（工具轮 + 收尾轮；Agent 模式、手上没状态）",
                n1 >= 1, str(n1))
        c.check("E1-bis 回答念的是**两条候选**，不是'要加什么'",
                "08:00" in ans1 and "09:00" in ans1 and "哪一条" in ans1,
                ans1[:120].replace("\n", " / "))
        c.check("E1-ter 那句假话被换掉（不许出现'确认条已经挂出来了'）",
                "确认条已经挂出来了" not in ans1, ans1[:80])
        c.check("E1-quater 这一轮没有真卡，只有 aux 候选",
                not [o for o in opts1 if o.get("kind") == "todo_remove"]
                and len(aux) == 1 and len(aux[0].get("todos") or []) == 2,
                str([o.get("kind") for o in opts1]))
        c.check("E1-quinquies 候选已落暂存（下一轮不再交给模型）",
                len(M._pending_remove_candidates(sid)) == 2,
                str(len(M._pending_remove_candidates(sid))))

        d2, n2 = chat([
            plain("（这一轮不该叫模型；叫了就是短路闸没挡住）"),
        ], "8点那一条")

        ans2 = d2.get("answer") or ""
        cards2 = [o for o in (d2.get("options") or []) if o.get("kind") == "todo_remove"]
        c.check("E2 第 2 轮「8点那一条」：**模型一次都没调**（候选状态挡住了 Agent 短路）",
                n2 == 0, str(n2))
        c.check("E2-bis 直接出 08:00 那条的删除卡",
                len(cards2) == 1 and cards2[0].get("start") == "08:00"
                and cards2[0].get("end") == "10:00",
                str([(o.get("start"), o.get("end")) for o in cards2]))
        c.check("E2-ter 回答是'要删的是这一条…点【确认删除】'，不是'要加什么'",
                "确认删除" in ans2 and "要加什么" not in ans2,
                ans2[:100].replace("\n", " / "))
        c.check("E2-quater 暂存里同时留着提案和候选（学生还能说'不对，换一条'）",
                M._pending_todo_remove(sid) is not None
                and len(M._pending_remove_candidates(sid)) == 2,
                str(M._pending_todo_remove(sid) is not None))
    return c.summary("E 批（端到端回放）")


def batch_g_gate():
    c = Checker()
    title("G. 闸：候选清单也算'在等学生回答'（`_any_pending` 的口径不变）")
    src = open(os.path.join(ROOT, "app", "main.py"), encoding="utf-8").read()
    c.check("G1 Agent 短路用的是 `_holding_choice`（不是只看 `_any_pending`）",
            "if _use_agent and not _holding_choice(session_id) and not _is_material:" in src)
    c.check("G2 `_holding_choice` 把三族候选清单都算进来（删/完成/改期）",
            "def _holding_choice(" in src
            and "_pending_remove_candidates(session_id)" in src
            and "_pending_todo_done_candidates(session_id)" in src
            and "_pending_retime_list(session_id)[0]" in src)
    c.check("G3 `_any_pending` 仍只认卡（候选清单不是卡——test_83 C 批的口径没被改宽）",
            "todo_remove_candidates" not in src.split("def _any_pending(")[1].split("def ", 1)[0])
    return c.summary("G 批（闸）")


def batch_w_wiring():
    c = Checker()
    title("W. 接线：兜底话术按意图 / 引擎落状态")
    from app.main import _no_card_answer
    add = _no_card_answer()
    rm = _no_card_answer("删掉去图书馆的待办")
    c.check("W1 默认（加待办）话术一个字没变（test_94 钉着）",
            "你再说一遍要加什么" in add and "确认加入" in add)
    c.check("W2 删待办那一路不再说'要加什么 / 确认加入'",
            "要加什么" not in rm and "确认加入" not in rm
            and "确认删除" in rm and "删掉" in rm,
            rm[:80].replace("\n", " / "))
    eng = open(os.path.join(ROOT, "app", "agent", "engine.py"), encoding="utf-8").read()
    c.check("W3 引擎把 ambiguous 写成 aux 候选（两个 kind 都在）",
            '"todo_remove_candidates"' in eng and '"todo_done_candidates"' in eng
            and '== "ambiguous"' in eng)
    return c.summary("W 批（接线）")


def main():
    code = 0
    ran = 0
    for label, fn in (("U 批（工具/解析器）", batch_u_tools),
                      ("E 批（端到端回放）", batch_e_replay),
                      ("G 批（闸）", batch_g_gate),
                      ("W 批（接线）", batch_w_wiring)):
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
