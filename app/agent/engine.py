"""ReAct Agent 引擎（人话：这是 Agent 的"大脑循环"——先想、再做、看结果、再想，直到能回答）。

ReAct = Reason(推理) + Act(行动)。
流程像人解题：
  1. 看用户问题 + 已有信息，先"想"下一步怎么办；
  2. 如果需要查东西/算东西，就"调用一个工具"；
  3. 拿到工具结果，再"想"下一步；
  4. 信息够了，就给出最终自然语言回答。

我们不套 LangChain 之类的框架，这个循环就几十行，评委一眼能看明白。
"""
import asyncio
import json
from typing import Any, Callable

from app.agent.public_view import public_view
from app.agent.tools import Tool
from app.config import DEBUG
from app.llm.gateway import ModelGateway


def _is_async(fn: Callable[..., Any]) -> bool:
    """判断一个函数是不是 async（人话：能不能用 await 等它）。"""
    return asyncio.iscoroutinefunction(fn)


# ── 工具结果截断 / 重复调用护栏（#127/A4）──────────────────────────────
# 学生一句话最多 6 轮；一轮可能查整周课表、列几十条待办。结果整段回灌给模型
# 既烧 token，也容易把真正要它看的那句挤掉。超过 4k 只留头尾，中间注明截断。
TOOL_RESULT_MAX = 4096
TOOL_RESULT_HEAD = 3000
TOOL_RESULT_TAIL = 1000


def _clip_tool_result(result) -> str:
    """工具结果超过 4k → head + tail，中间写明截断（提案已先解析，不受影响）。"""
    s = result if isinstance(result, str) else str(result)
    if len(s) <= TOOL_RESULT_MAX:
        return s
    cut = len(s) - TOOL_RESULT_HEAD - TOOL_RESULT_TAIL
    return (s[:TOOL_RESULT_HEAD]
            + f"\n…[工具结果过长，已截断 {cut} 字符；完整内容只进服务端日志]…\n"
            + s[-TOOL_RESULT_TAIL:])


def _tool_result_is_error(result) -> bool:
    """这次工具结果是"可以重试"的错误吗（参数错 / 工具内部错 / 没这只工具）？"""
    s = result if isinstance(result, str) else str(result)
    return ("时参数不对" in s or "时出错了" in s
            or "没有名为" in s or s.lstrip().startswith('{"error"'))


class AgentEngine:
    """轻量 ReAct 引擎（人话：把"模型 + 工具箱 + 系统设定"组合起来，跑上面的循环）。"""

    def __init__(
        self,
        llm=None,
        tools: dict[str, Tool] | None = None,
        system_prompt: str = "",
        session_id: str = "",
        llm_override: dict | None = None,
    ) -> None:
        # 出口统一：不管有没有外部注入的客户端，一律过网关（记账 + 工具调用标准化）。
        # 注入的本身就是网关时直接沿用，免得套两层、一笔调用记两次账。
        # user 用会话 id——管理台那张用量表就能看出"是哪位学生在问"。
        self.llm = llm if isinstance(llm, ModelGateway) else ModelGateway(
            user=session_id or "内部:agent", override=llm_override, client=llm
        )
        # 学生端自定义 API 配置（{base_url, model, api_key}），优先于服务器配置
        self.llm_override = llm_override
        self.tools: dict[str, Tool] = tools or {}
        self.system_prompt = system_prompt
        # 会话 id：本轮生成的确认卡从这里传给"待确认暂存"，
        # 学生下一句回"确认"时系统据此找到那张卡（跟模型判断无关，纯确定性）
        self.session_id = session_id
        # trace 记录每一步在干嘛，前端可以展示成"思考轨迹"，是演示 Agent 推理的关键
        self.trace: list[dict] = []
        # 规划模块调 propose_slots 时，把候选结构化选项暂存这里，最后带给前端
        self.options: list[dict] = []
        # 流式回调（07 号刀）：**默认 None**，那时引擎的行为与改前逐字一致。
        # 为什么是回调而不是把 run() 改成异步生成器：`/api/chat` 的 JSON 出口被
        # 227 处测试与 plan.html/station.html 读着，生成器化会一次性波及整仓；
        # 只有 SSE 那一条新分支需要一个"边跑边推"的口子（test_49 F 批钉这条）。
        self._on_event = None

    async def _emit(self, event: dict) -> None:
        """往流式出口推一个事件；没挂回调就是空操作。"""
        if self._on_event is not None:
            await self._on_event(event)

    async def _trace(self, entry: dict) -> None:
        """记一条思考轨迹，顺手推给流式出口（"卡死"变"在想"靠的就是这一步早发）。"""
        self.trace.append(entry)
        await self._emit({"k": "trace", "v": entry})

    async def _ask(self, messages: list[dict]) -> dict:
        """问模型一次：挂了回调就走流式（正文字一块块推出去），否则照旧整段拿。

        ℹ️ #86 把这里原来那句「只有最后一步才有 content、前面几步一个正文块都不会吐」**否证了**：
           实测（副本数据 + 真实 Key、走 `on_event` 的流式那一路）调工具那一轮
           吐了 14 个 token 块、组装完的 `content` 有 23 字 —— 就是「我先看一下你的课表和待办，
           确认是哪一条冲突了。」那句话。所以"流了半句又去调工具"**是会发生的**，
           而那句半截话今天先流进气泡、`done` 一到就被权威答案重建掉 —— 引擎这一头把它
           写进 `🤔 思考` 行，它才不会说完就消失（本单的主修，护栏 test_97 E 批）。
        """
        if self._on_event is None:
            return await self.llm.chat(messages, tools=self._schemas(),
                                       override=self.llm_override)
        msg: dict | None = None
        async for ev in self.llm.stream(messages, tools=self._schemas(),
                                        override=self.llm_override):
            if ev["k"] == "token":
                await self._emit(ev)
            else:
                msg = ev["v"]
        return msg or {"role": "assistant", "content": ""}

    def _schemas(self) -> list[dict] | None:
        """把所有工具翻译成模型能用的格式；没有工具就返回 None（模型只用文字回答）。"""
        if not self.tools:
            return None
        return [t.to_schema() for t in self.tools.values()]

    async def run(self, user_input: str, context: dict | None = None,
                  history: list[dict] | None = None, on_event=None) -> dict:
        """跑一轮 ReAct，返回 {answer: 最终回答, trace: 思考轨迹}。

        :param user_input: 用户这次说的话
        :param context: 可选背景信息（比如当前用户、当前周次），会作为系统提示补充
        :param history: 之前聊过的若干轮 [{role: user/assistant, content: ...}]。
                       带上它 Agent 才知道"上一轮我们商量到哪了"——比如提完一个
                       时间安排建议后，学生说"可以"，它得知道"可以"指的是哪个方案。
        :param on_event: 可选的流式回调（`async def cb(event: dict)`）。给了就把
                       `{"k":"token"|"trace"}` 边跑边推出去；不给就是改前那条路。
        """
        self._on_event = on_event
        # #127/A4：本轮已经调过的工具（同 name + 同参数）。第二次相同就跳过，
        # 避免模型在原地打转；第一次是"可重试错误"时允许再试一次。
        self._seen_calls: dict[tuple[str, str], Any] = {}
        self._retried_calls: set[tuple[str, str]] = set()
        # 1) 组装对话历史：系统设定 + 可选背景 + 过往对话 + 本次问题
        messages: list[dict] = [{"role": "system", "content": self.system_prompt}]
        if context:
            messages.append(
                {
                    "role": "system",
                    "content": "已知背景信息：" + json.dumps(context, ensure_ascii=False),
                }
            )
        # 只接收 user / assistant 两种角色的纯文字消息。
        # 中间的工具调用过程不回溯 —— 少了些细节，但换来稳定（不会出现
        # tool_call_id 对不上的报错），而且最终答案里本就包含结论。
        if history:
            for h in history:
                role = h.get("role")
                if role in ("user", "assistant") and h.get("content"):
                    messages.append({"role": role, "content": h["content"]})
        messages.append({"role": "user", "content": user_input})

        # 最多思考 6 轮，防止模型死循环（人话：想太久就停下，给个兜底回答）
        max_steps = 6
        for step in range(1, max_steps + 1):
            # 2) 让模型基于当前历史回一句（可能含 tool_calls）
            msg = await self._ask(messages)

            # 3) 如果模型想调用工具
            if msg.get("tool_calls"):
                # ★ #86：「🤔 思考」这一行从 `_ask` **之前**搬到了之后 —— 为的是带上模型这一轮
                #   自己先说的那句话。实测（副本数据 + 真实 Key，两句各走了一轮工具）：
                #     「我先看一下你的课表和待办，确认是哪一条冲突了。」（23 字）
                #     「我先看一下这周的课表。」（11 字）
                #   改前这里是个**空标记**，前端把空行过滤掉 ⇒ 学生看到的是"它没说要看什么就查出东西了"。
                #   "思考轨迹看不全"的根**不在界面**，是这句话在源头就被丢了（护栏 test_97 E 批钉这一句）。
                #   那一轮没有 content 时照旧是空行（`answer: ""`）—— 形状与改前一致、仍旧被前端过滤，不编造。
                await self._trace({"step": step, "phase": "🤔 思考",
                                   "answer": str(msg.get("content") or "").strip()})
                # 把模型"我想调工具"这句原样存进历史（DeepSeek 要求工具结果要对应上）
                messages.append(msg)
                for tc in msg["tool_calls"]:
                    fn_name = tc["function"]["name"]
                    # 模型给的参数可能是字符串形式的 JSON，安全解析；有的客户端直接给 dict
                    raw_args = tc["function"].get("arguments")
                    if isinstance(raw_args, dict):
                        args = raw_args
                    else:
                        try:
                            args = json.loads(raw_args or "{}")
                        except Exception:
                            args = {}

                    await self._trace(
                        {"step": step, "phase": "🔧 调用工具", "action": fn_name, "args": args}
                    )

                    tool = self.tools.get(fn_name)
                    # #127/A4：同一 (name, 参数) 第二次调用就跳过；第一次是"可重试错误"
                    # 时允许再试一次（临时失败别当死循环）。参数按 key 排序，避免键序不同漏判。
                    call_key = (fn_name, json.dumps(args, sort_keys=True,
                                                    ensure_ascii=False, default=str))
                    prev = self._seen_calls.get(call_key)
                    skipped_dup = False
                    if tool and prev is not None:
                        if _tool_result_is_error(prev) and call_key not in self._retried_calls:
                            self._retried_calls.add(call_key)
                        else:
                            skipped_dup = True
                            result = ("这次参数和上一次完全相同，已跳过重复调用。"
                                      "请换参数，或直接回答学生。")
                            await self._trace({
                                "step": step, "phase": "🔁 重复调用已跳过",
                                "action": fn_name, "args": args,
                            })
                    if skipped_dup:
                        pass
                    elif not tool:
                        result = f"错误：没有名为 {fn_name} 的工具"
                        self._seen_calls[call_key] = result
                    else:
                        # 真正执行工具函数（跑的是 Tool.run，里面带错误围栏：
                        # 模型传错参数也不会把整轮对话搞崩，只会拿到一句看得懂的提示）
                        result = (await tool.run_async(**args)) if _is_async(tool.func) \
                            else tool.run(**args)

                        # 规划模块用 propose_slots 把候选"交给前端渲染成卡片"：
                        # 抓它的结构化参数，作为响应里的 options 带回去
                        if fn_name == "propose_slots":
                            # #127/A1：优先新数组 `options`，旧字符串 `options_json` 兼容。
                            raw = args.get("options")
                            if raw is None:
                                raw = args.get("options_json")
                            if isinstance(raw, str):
                                try:
                                    raw = json.loads(raw)
                                except Exception:
                                    raw = None
                            if isinstance(raw, list):
                                # ★ #115：模型传的是**它自己拼的 JSON**，工具描述只要求
                                #   title/date/start/end 四个字段（`planner.py:6643`），
                                #   而前端要 `weekday` 和 `minutes` 才画得出
                                #   「2026-11-07（周六）· 约 90 分钟」，更要 `kind`
                                #   才接得上确认条那一支（没 kind 就穿透到老的【确认所选】，
                                #   屏幕上既没弹窗、勾两条也只写一条）。
                                #   缺的字段系统算得出来，补在这里一处，前端一个字不用改。
                                from app.modules.planner import normalize_slot_cards
                                self.options = normalize_slot_cards(raw)

                        # 课表修改提案：同样抓参数给前端渲染「确认修改」卡。
                        # 学生点确认后由前端直接调 /api/timetable/apply 写入——
                        # 写入权不在模型手里，从根上杜绝"嘴上说删了、数据没变"。
                        elif fn_name == "propose_timetable_change":
                            # #127/A1：优先新数组 `courses`，旧字符串 `courses_json` 兼容。
                            raw = args.get("courses")
                            if raw is None:
                                raw = args.get("courses_json")
                            if isinstance(raw, str):
                                try:
                                    raw = json.loads(raw)
                                except Exception:
                                    raw = None
                            if isinstance(raw, list) and raw:
                                self.options = [{
                                    "kind": "timetable_change",
                                    "summary": str(args.get("change_summary") or "修改课表"),
                                    "courses": raw,
                                }]

                        # 通用"结果即提案"：工具返回带 __proposal__ 的 JSON（如
                        # propose_course_change，新课表由服务端算好），直接变确认卡。
                        # 同一轮模型可能连出多张提案（如"周二早上的课"有两节），都保留让学生挑。
                        if isinstance(result, str) and "__proposal__" in result:
                            try:
                                parsed = json.loads(result)
                                prop = parsed.get("__proposal__") if isinstance(parsed, dict) else None
                                if isinstance(prop, dict):
                                    # 只有"课表提案"之间才谈得上并存（多张修改卡叠加着落库）。
                                    # 候选时间段（kind 为空）和清空提案不参与叠加，各占各的位置，
                                    # 免得一张清空弹窗把学生还没选的时间候选给顶掉。
                                    same_kind = all(
                                        o.get("kind") == prop.get("kind")
                                        for o in self.options if o.get("kind"))
                                    if self.options and same_kind:
                                        self.options = self.options + [prop]
                                    else:
                                        self.options = [prop]
                            except Exception:
                                pass

                        # ★ 删/完成工具说"命中多条"时，把候选**写进会话状态**。
                        #   为什么必须落状态：模型这条路以前一个字节都不留，下一句
                        #   「8点那一条」再交给模型时，它手里没有候选清单（只有聊天文字），
                        #   只能重新查一遍；查回来还是两条，于是又"命中多条"。
                        #   存成 aux kind：前端不渲染、确认条恢复时跳过，只给下一轮解析用。
                        #   判据只在这一处：确定性分支自己也会存同一种 kind，格式必须一致。
                        if fn_name in ("propose_todo_remove", "propose_todo_done") \
                                and isinstance(result, str):
                            try:
                                parsed = json.loads(result)
                            except Exception:
                                parsed = None
                            cand = (parsed.get("candidates")
                                    if isinstance(parsed, dict)
                                    and parsed.get("status") == "ambiguous" else None)
                            if isinstance(cand, list) and cand:
                                kind = ("todo_remove_candidates"
                                        if fn_name == "propose_todo_remove"
                                        else "todo_done_candidates")
                                aux = {
                                    "kind": kind,
                                    "todos": cand,
                                    "summary": ("待删候选" if fn_name == "propose_todo_remove"
                                                else "待标记候选"),
                                }
                                # 同一轮只留一份；真提案不许被候选清单顶掉。
                                self.options = [o for o in self.options
                                                if o.get("kind") != kind] + [aux]
                        self._seen_calls[call_key] = result

                    # 4) 把工具结果作为"tool"角色消息回灌给模型，让它继续想
                    #    超过 4k 只留头尾（提案已在上面解析过，不受截断影响）。
                    tool_content = _clip_tool_result(result)
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": tool_content,
                        }
                    )
                    # ⚠️ #60-B：**上面那一路必须保持原文。**
                    # 工具返回值里那些「候选卡已经挂在下面…严禁说已经写好了」是**模型下一步的依据**，
                    # 把它一起洗掉不是隐私问题、是把 ReAct 循环改坏（护栏 C2 钉的就是模型那一头拿到的原文）。
                    if DEBUG:
                        print(f"[tool-raw] {fn_name}: {tool_content[:600]}")   # 原文只进服务端日志
                    await self._trace(
                        {
                            "step": step,
                            "phase": "📦 工具结果",
                            "action": fn_name,
                            # 轨迹是给学生/评委看的 → 只放**给人那一份**（收在写侧，不在前端打码）
                            "result": public_view(fn_name, result),
                        }
                    )
                # 拿到工具结果，进入下一轮"再想"
                continue

            # 5) 模型没调工具，说明它觉得可以直接回答了
            answer = msg.get("content") or "（我这会儿没拿到回答，稍后再问我一次）"
            await self._trace({"step": step, "phase": "💡 最终回答", "answer": answer})
            return self._finish(answer)

        # 6) 超过步数限制仍没结论
        return self._finish("我思考了几轮还是没完全理清楚，能换个说法、或给多一点信息吗？")

    def _finish(self, answer: str) -> dict:
        """收尾：把本轮生成的提案交给上层暂存。

        为什么要存？学生下一句很可能就是一句"确认"。这一步如果指望模型自己判断，
        它就会回"我没有权限删除"，链路当场断掉。存下来之后由系统执行，跟模型无关。
        """
        from app.agent.pending import save_pending
        save_pending(self.session_id, self.options)
        return {
            "answer": answer,
            "trace": self.trace,
            "options": self.options,
            "awaiting_choice": bool(self.options),
        }
