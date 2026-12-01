# -*- coding: utf-8 -*-
"""B7 护栏：Agent 自动分流 —— 多目标/多动作走 Agent，简单句仍走确定性快路。

用户原话（2026-11-30）：「agent 分流我也感觉可以做，现在思考确实太呆子了」。

为什么只做"多目标/多动作"这一档：
  这不是第二套意图判定，它只决定"要不要升级到 Agent"；判错的最坏结果是
  "该走快路的句子多问了一次模型"，不会替学生办错事。闲聊/问事一律不接管。

本批三组：
  U 判定：原话多目标 → 走；简单加待办 → 不走；清空课表 → 不走；闲聊 → 不走；env 可关；
  E 端到端：原话真的进 `_run_agent_loop`、trace 里有「自动分流」；简单句不进；
            显式 agent_mode=true 仍全走；
  W 接线：短路条件用 `_use_agent`；meta 记实际走没走；reasons 有自动分流那一条。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import (Checker, make_client, sandbox, seed_todos, title,  # noqa: E402
                      write_timetable)

MSG = "帮我周末加两个代办，一个周六早上去图书馆，一个周日去健身房"
MAIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "app", "main.py")
STUDENT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "app", "static", "student.html")


def main():
    c = Checker()

    # ------------------------------------------------------------ U 判定
    title("U. 判定：只接管多目标/多动作")
    with sandbox():
        import app.main as M
        from app.agent.intent import INTENT_ADD_TODO, INTENT_CHAT, INTENT_CLEAR_TIMETABLE

        c.check("U1 原话（一个…一个…）→ 走 Agent",
                bool(M._auto_agent_reason(MSG, INTENT_ADD_TODO, None)))
        c.check("U2 简单「加个健身」→ 不走",
                M._auto_agent_reason("加个健身", INTENT_ADD_TODO, None) == "")
        c.check("U3 「把课表整个清掉」→ 不走（没有多目标）",
                M._auto_agent_reason("把课表整个清掉", INTENT_CLEAR_TIMETABLE, None) == "")
        c.check("U4 「分别加个健身和游泳」→ 走",
                bool(M._auto_agent_reason("分别加个健身和游泳", INTENT_ADD_TODO, None)))
        c.check("U5 闲聊（意图不是动日程）→ 不走",
                M._auto_agent_reason("加两个好友聊聊", INTENT_CHAT, None) == "")
        c.check("U5-bis 语义层给了 add_todo、规则层没接住，也照样认",
                bool(M._auto_agent_reason(MSG, None, INTENT_ADD_TODO)))

        saved = M._AGENT_AUTO_DEFAULT
        M._AGENT_AUTO_DEFAULT = False
        try:
            c.check("U6 CAMPUSTIME_AGENT_AUTO 关掉 → 不走",
                    M._auto_agent_reason(MSG, INTENT_ADD_TODO, None) == "")
        finally:
            M._AGENT_AUTO_DEFAULT = saved

    # ------------------------------------------------------------ E 端到端
    title("E. 端到端：原话进引擎、简单句不进")
    with sandbox():
        import app.main as M
        called = []
        orig = M._run_agent_loop
        orig_cfg = M.get_llm_config
        orig_cls = M.classify

        async def fake(**kw):
            called.append(kw.get("message"))
            return {"module": kw.get("module_key"), "session_id": kw.get("session_id"),
                    "answer": "AGENT", "trace": [], "options": [],
                    "awaiting_choice": False}

        async def fake_classify(*a, **k):
            return None

        with_key = lambda *a, **k: {"api_key": "test-key", "base_url": "http://x", "model": "m"}
        no_key = lambda *a, **k: {"api_key": "", "base_url": "http://x", "model": "m"}
        M._run_agent_loop = fake
        M.classify = fake_classify
        try:
            M.get_llm_config = with_key
            cli = make_client()
            r1 = cli.post("/api/chat", json={"message": MSG, "module": "planner",
                                             "session_id": "b7e1"})
            d1 = r1.json() or {}
            c.check("E1 多目标自动走 Agent",
                    d1.get("answer") == "AGENT" and len(called) == 1,
                    (d1.get("answer"), len(called)))
            c.check("E1-bis trace 里写明「自动分流」",
                    any("自动分流" in (t.get("phase") or "")
                        for t in (d1.get("trace") or [])),
                    [t.get("phase") for t in (d1.get("trace") or [])[:3]])

            r2 = cli.post("/api/chat", json={"message": "加个健身", "module": "planner",
                                             "session_id": "b7e2"})
            d2 = r2.json() or {}
            c.check("E2 简单句仍走确定性快路（没进引擎）",
                    len(called) == 1 and d2.get("answer") != "AGENT",
                    (len(called), (d2.get("answer") or "")[:30]))

            r3 = cli.post("/api/chat", json={"message": "加个健身", "module": "planner",
                                             "agent_mode": True, "session_id": "b7e3"})
            d3 = r3.json() or {}
            c.check("E3 显式 agent_mode=true 仍全走 Agent",
                    d3.get("answer") == "AGENT" and len(called) == 2,
                    (d3.get("answer"), len(called)))

            # E4：无 Key 时多动作句子**不自动分流**（否则会掉进 Mock，答成“挑个时间段”）。
            #     用「把健身挪到明天，然后提醒我」：确定性改期分支应直接出卡。
            import datetime
            write_timetable([{"day": 1, "start": "08:00", "end": "09:40",
                              "course": "高数", "location": "A"}])
            seed_todos([{"title": "健身", "date": datetime.date.today().isoformat(),
                         "start": "10:00", "end": "11:00"}])
            M.get_llm_config = no_key
            before = len(called)
            r4 = cli.post("/api/chat", json={
                "message": "把健身挪到明天，然后提醒我", "module": "planner",
                "session_id": "b7e4"})
            d4 = r4.json() or {}
            c.check("E4 无 Key 时多动作不自动分流（确定性改期，不进引擎/Mock）",
                    len(called) == before and d4.get("answer") != "AGENT"
                    and bool(d4.get("options")),
                    (len(called), (d4.get("answer") or "")[:50]))
        finally:
            M._run_agent_loop = orig
            M.get_llm_config = orig_cfg
            M.classify = orig_cls

    # ------------------------------------------------------------ W 接线
    title("W. 接线：短路条件 / meta / reasons / env")
    src = open(MAIN, encoding="utf-8").read()
    c.check("W1 短路条件用 `_use_agent`（不是只看手动开关）",
            # #128：状态那一维换成 `_holding_choice`（卡或候选清单）；`_any_pending`
            # 仍只认卡，别把候选清单塞进它的语义（test_83 C 批钉着）。
            "if _use_agent and not _holding_choice(session_id) and not _is_material:" in src)
    c.check("W2 meta 记的是「实际走没走」",
            'meta["agent_mode"] = _use_agent' in src)
    c.check("W3 自动分流写进 reasons（学生端/管理台看得见）",
            '"🧭 自动分流：多目标/多动作 → Agent"' in src)
    c.check("W4 环境变量可关", "CAMPUSTIME_AGENT_AUTO" in src)
    c.check("W5 判定只认「多目标词/一个…一个…」，没有第二套意图表",
            "_MULTI_ACTION_WORDS" in src and "_MULTI_ACTION_RE" in src
            and "def _auto_agent_reason" in src)
    stu = open(STUDENT, encoding="utf-8").read()
    c.check("W6 前端文案同步：默认自动分流 + 勾选=每句都走（不再是'默认关'那套）",
            "自动分流" in stu and "每一句都走" in stu
            and "Agent 模式（全部）" in stu)

    print(c.summary("B7 Agent 自动分流"))
    return c


if __name__ == "__main__":
    main()
