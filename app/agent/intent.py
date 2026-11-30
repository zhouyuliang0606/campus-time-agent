"""意图兜底层（人话：规则接不住时，还有两道兜底：样本库 + 语义层）。

为什么要有这一层
================
学生报障原话：「**很多的字都是接不住的，你现在能接住的都是我测试给的**」。

这句话点破了要害。过去每报一次就往词表里加一条（`_ADD_INTENT` 加个词、
`_GO_INTENT_RE` 认一种句式、main.py 再来一张 `_FIND_CARD_WORDS`）——
`planner.py` 里已经堆到 **30 多张**关键词/正则表，`router._QUICK_MAP` 还有
**50 多个**硬编码词，全是 `if keyword in text` 这种朴素子串匹配。
这是在**拿字符串匹配干语义理解的活**，词表加多长都收敛不了：
中文口语的写法是无限的，而"你说一句我补一词"永远慢一拍。

这一层换了个思路：**把「听懂人话」和「动手执行」彻底切开**。

    ┌─ 判定层（可换、可兜底、可以交给模型）──────────────┐
    │  ① 样本库：历史成功原话模糊匹配         ← 本文件   │
    │  ② 语义：问一次 LLM，只要回 JSON 意图   ← 本文件   │
    │  ③ 规则：30 张词表，命中就走，零成本零延迟（兜底）  │
    └──────────────────────────────────────────────────┘
    ┌─ 执行层（系统独占，模型永远碰不到）────────────────┐
    │  查空档 · 排期 · 出候选卡 · 写库                    │
    └──────────────────────────────────────────────────┘

② 那一层让 LLM 干的活**只有一件**：把这句话听懂、输出结构化意图。
它拿不到任何写库接口，也碰不到排期算法——拿到 JSON 之后，查空档、摊候选、
出卡、写库走的**还是 planner.py 那套老代码**。所以「AI 只提案、系统才执行」
这条架构主张一条不破；变的只是"听懂人话"这一步不再由正则独占。

成本：只有规则接不住才往下走一层，常规说法**零 API 调用、零延迟**。
没配 key 就自动跳过 ②，③ 样本库照样离线兜底（演示不依赖 key）。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time

from app import clock      # #56-A：取现在只有一个出口（`import datetime` 在这轮之后没人用了，删）

# ── 意图白名单 ────────────────────────────────────────────────────────────
# 语义层只许从这几项里挑一个。它吐出别的（或者吐了个新词）一律当 chat，
# **绝不让模型自己发明一种意图**——那是执行权的口子，堵死在这里。
INTENT_ADD_TODO = "add_todo"          # 想把一件事加进日程（说没说时间都算）
INTENT_REMOVE_TODO = "remove_todo"    # 想删掉一条待办
INTENT_LIST_TODO = "list_todo"        # 想看看自己有哪些待办
INTENT_FIND_CARD = "find_card"        # 在找刚才那张确认卡 / 弹窗
INTENT_RETIME = "retime_todo"         # 想把已排好的某件事换个时间
INTENT_DONE = "done_todo"             # 想把一条已有的待办标记为已完成
INTENT_CLEAR_TIMETABLE = "clear_timetable"   # 想清空课表
INTENT_LIST_COURSE = "list_course"  # 在**问课**（#65：「我今天有什么课」）。规则层的预判，
                                    # 提示词里**不枚举**它——语义层不许发明意图，这里只给规则层一个落点，
                                    # 作用是让「查课优先于查待办」有依据，不是新造一条执行路径。
INTENT_CUSTOM_RECORD = "custom_record"       # 想把一件事**登记到驿站开的某项服务**（失物招领…）
INTENT_CHAT = "chat"                  # 以上都不是

KNOWN_INTENTS = (
    INTENT_ADD_TODO, INTENT_REMOVE_TODO, INTENT_LIST_TODO,
    INTENT_FIND_CARD, INTENT_RETIME, INTENT_DONE,
    INTENT_CLEAR_TIMETABLE, INTENT_CUSTOM_RECORD, INTENT_LIST_COURSE, INTENT_CHAT,
)

# ── 类型（module）白名单 ─────────────────────────────────────────────────────
# 「这句话归哪个类型/模块管」和「想干什么（intent）」现在是**同一次判定**一起给出的：
# 主判定这一层（样本库 → LLM），`router._QUICK_MAP` 那 50 多个关键词只当**兜底**。
# 放这里而不是 router.py，是为了让 router 反向复用（依赖方向 router → intent，单向、不成环）。
MODULE_KEYS = ("schedule", "faq", "express", "takeout", "planner",
               "lostfound", "repair", "notice", "station", "admin")

# 每个类型（module）的人话说明。**只写一份**：语义层的提示词、router 的对照表、
# 文档里的说明，都从这儿取——省得三处各写一份、改一处忘两处。
MODULE_MEANING = {
    "schedule": "课表/时间安排/复习计划/空闲时间",
    "faq": "校园规定/地点/办事流程等问答（答案从知识库检索）",
    "express": "学生查自己的快递/取件码/滞留",
    "takeout": "学生查外卖订单/取餐点/待取",
    "planner": "学生个人日程（给待办排时间、周表月表、加/删/改待办）",
    "lostfound": "丢东西/捡到东西/失物招领",
    "repair": "设施报修/东西坏了/维修",
    "notice": "公告/通知",
    "station": "驿站商户侧（监听台账/主动推送/客服人格）",
    "admin": "管理知识库/配置客服人格",
}

# 拿不准时的默认类型。挑 faq 而不是 planner：**答一句，比替学生办错一件事安全**。
DEFAULT_MODULE = "faq"

# 校历类事实词（#42-A）：这几件事**既不在待办里、也不在课表里**，只有知识库/校历知道。
# 一张表三处用：router 的关键词兜底、日程栏里"这句不归日程管"那道闸、护栏的形状断言。
# 故意**不收"考试"**：「考试安排」既可能是"给我排复习"也可能是"校历上的考试周"，
# 收进来会误伤排期那一路（施工单 §2.2a 同一口径）。
CALENDAR_FACT_WORDS = ("放假", "开学", "校历", "报到", "截止")


def asks_calendar_fact(text: str) -> bool:
    """这句问的是**校历类**校园事实吗（放假/开学/校历/报到/截止）？"""
    t = text or ""
    return any(w in t for w in CALENDAR_FACT_WORDS)

# 意图 → 该交给哪个模块。语义层没给 module（或给了个不认得的）时靠它兜住，
# 保证判定层永远吐得出一个合法类型，调用方不用再判空。
INTENT_MODULE = {
    INTENT_ADD_TODO: "planner", INTENT_REMOVE_TODO: "planner",
    INTENT_LIST_TODO: "planner", INTENT_FIND_CARD: "planner",
    INTENT_RETIME: "planner", INTENT_DONE: "planner",
    INTENT_CLEAR_TIMETABLE: "planner",
    INTENT_LIST_COURSE: "schedule",        # 问课归课表那一栏管（#65）
    INTENT_CHAT: DEFAULT_MODULE,
}

# 每个意图的**人话**说法。跟 `MODULE_MEANING` 一个道理：只写一份。
# 给学生看的思考轨迹（"我把这句听成：办事（加待办）"）、`/classify` 的排查输出，
# 都从这儿取——不许再各写一张表，那必然有一处会跟这里漂掉。
INTENT_MEANING = {
    INTENT_ADD_TODO: "加待办",
    INTENT_REMOVE_TODO: "删待办",
    INTENT_LIST_TODO: "看待办列表",
    INTENT_FIND_CARD: "找确认卡",
    INTENT_RETIME: "改时间",
    INTENT_DONE: "标记完成",
    INTENT_CLEAR_TIMETABLE: "清空课表",
    INTENT_LIST_COURSE: "查课表",              # 只读的一种（#65；给学生看的"我是这么想的"取这份）
    INTENT_CUSTOM_RECORD: "登记一件事（驿站开的服务）",
    INTENT_CHAT: "问事 / 闲聊",
}

# 「这一句是**哪一档**判出来的」的人话。判定层三档的顺序见 `classify`。
# ⚠️ 有 key、没 key 的机器上这句话是不一样的 —— 演示时"依据"那一栏就是拿它填的，
#    所以措辞要让学生/评委一眼看出"这次没花 API"还是"这次问了模型"。
SOURCE_MEANING = {
    "sample": "样本库（以前真办成功过的说法，零成本、离线也能跑）",
    "llm": "语义层（这一步做了一次语义判断，只做分类）",
    "rule": "规则层（关键词预检兜底）",
    "none": "三档都没给出结论，主链路会照原样答一句",
}

# ★ 2026-09-30 补：**不需要"字段"就能办**的意图。
#   "字段"= 事名/时长/钟点/日期。这几条只要知道"想干什么"就够执行了：
#   列待办、找卡片、清课表 —— 它们不吃事名，样本库半命中可以直接用，省一次 API。
#   其余（加/删/改/完成）**必须**拿到事名，事名认错了比没认出来严重得多，
#   所以半命中时不敢复用，一律回去问模型现读（见 classify）。
_FIELDLESS_INTENTS = (INTENT_LIST_TODO, INTENT_FIND_CARD,
                      INTENT_CLEAR_TIMETABLE, INTENT_CHAT)


def module_hint(intent: str | None, fallback: str = DEFAULT_MODULE) -> str:
    """由意图推类型（人话：不知道归哪个模块管，就看它想干什么）。

    加/删/改/看清单一律归 planner——"想动自己的日程"这件事，类型是确定的；
    只有 chat（什么都没想干 / 只是在问）才需要看**问的内容**，那由语义层给 module。
    """
    got = INTENT_MODULE.get(intent or "")
    return got if got in MODULE_KEYS else (
        fallback if fallback in MODULE_KEYS else DEFAULT_MODULE)


def module_ok(module: str) -> bool:
    """「这个 module 是不是真的有人接」——**判据只写这一处**。

    固定那十个键写在 `MODULE_KEYS` 里；低代码那一路是 `custom:<服务id>`，
    它的合法性**不看字符串像不像**，而是回查 `services.json`（见 `store.service_of_module`）：
    服务不存在就回 False。这条是 #22 单子 4 的红线 ——
    语义层是可以被 prompt 影响的，如果"长得像 custom:xxx"就算数，
    模型编一个服务名就能把一句话送到一条没人核对的执行路径上。

    ⚠️ 判定层/路由/主链路**都得调这个函数**，别各写一份 `in MODULE_KEYS`：
    那份数一旦不一致，就会出现"某一档认、某一档不认"的中间态（最难查的那类 bug）。
    """
    if module in MODULE_KEYS:
        return True
    from app import store
    return store.is_custom_module(module or "")


# ── 「这句话是在问，还是在让我办事」────────────────────────────────────────
# 这是判定层的**地基**，不是又一张关键词表：多义词（"安排"既是名词又是动词）
# 是子串匹配的天生盲区，词表补多长都收敛不了。所以这里只给一个**粗信号**，
# 用它决定"要不要升级到语义层复核"，**绝不用它下结论**——真正拍板的是语义层。
# 故意取宽：宁可疑一下、多问一次，也别漏判（漏判的代价是规则继续替学生办错事）。
QUESTION_RE = re.compile(
    r"吗|呢|谁|哪|是不是|能不能|可不可以|要不要|行不行|好不好|对不对|"
    r"咋|怎么|如何|为什么|为啥|几点|多少|多久|多长时间|多远|"
    r"有没有|啥|什么|干嘛|干啥|看看|查查")
_QUESTION_TAIL_RE = re.compile(r"[？?]\s*$")


def looks_like_question(text: str) -> bool:
    """粗判"这像是在问"（人话：先分它是问我事、还是让我办事）。

    它只决定"要不要复核"，所以宽一点是安全的（最坏多问一次语义层），
    而窄一点会漏掉口语问句、让关键词表继续替学生办错事。
    """
    t = (text or "").strip()
    if not t:
        return False
    return bool(_QUESTION_TAIL_RE.search(t) or QUESTION_RE.search(t))


# ── 「这句话是在报身体状态，还是在让我办事」──────────────────────────────────
# 实测（2026-09-30）：`我饿了` 在规则层是**干净**的（`wants_add_todo` 返回 False），
# 可线上**语义层把它判成了 add_todo**，于是一张写着「饿」的待办卡挂到了学生眼前。
# 病根：模型把"状态"读成了"指令"——他说自己饿，**不等于**让系统替他排一顿饭。
# 提示词里补例子（见 `_intent_system()`）只能降低概率、消不掉（模型是非确定性的），
# 所以这里再补一条**确定性否决**，跟问句守卫同款：
# **宁可漏判掉回老路，不可替学生瞎排。**
#
# 词表**宁小勿大**，只收几乎不可能单独构成"真事名"的纯生理状态词。
_PHYSIO_WORDS = ("饿", "困", "累", "渴", "饱", "撑", "疲惫", "疲倦")
# 行动词/事名：只要出现一个，就说明他不但报了状态、还说清了想干什么
# （「我饿了想吃饭」「帮我安排晚饭」），这种**不算**纯状态句，照常走老路。
# ⚠️ 刻意不收"点"——「有点饿」里的"点"是程度词，收了它这条守卫就形同虚设；
#    "点外卖"由"外卖/订/买"接住。
_PHYSIO_ACTION_WORDS = (
    "吃", "喝", "睡", "休息", "买", "订", "叫", "外卖", "饭", "面", "餐",
    "去", "来", "做", "写", "看", "复习", "学习", "上课", "背", "练", "跑",
    "健身", "运动", "帮我", "安排", "加", "记", "提醒", "预约", "排",
)
# 同字词的干扰：「困难/渴望/积累」里也有上面那些字，可它们说的不是身体状态。
# 先把它们**摘掉**再判（不是整句否决——「我好饿，作业好难，好困难」仍该按状态句处理）。
_PHYSIO_FALSE_FRIENDS = ("困难", "困惑", "困扰", "饱和", "饱腹", "积累", "累积",
                         "劳累", "渴求", "渴望", "饿了吗")
# 程度词/语气词/人称：「有点饿」「我好累了」「我饿了」摘掉这些还是"饿/累"。
_PHYSIO_FILLER = ("有点", "一点点", "一点儿", "一点", "非常", "特别", "真的",
                  "实在", "简直", "快要", "死了", "好", "太", "很", "啊", "呀",
                  "吧", "呢", "嘛", "哦", "嗯", "哈", "哎", "诶", "了", "的",
                  "我", "你", "他", "她", "它", "自己", "现在", "最近")
# 报了**钟点**（不是日期）→ 更像在安排事，不算纯感叹：「我饿了」里不会有 18:00。
_PHYSIO_CLOCK_RE = re.compile(r"[0-9０-９]|点|分钟|小时|钟头")
_PHYSIO_MAX_LEN = 15          # 只认短促的感叹；长句里那几个字多半是别的意思


def physio_state_only(text: str) -> bool:
    """这句是不是**纯生理状态感叹**（人话：他在说自己饿/困/累，不是在让你排事）。

    三条同时成立才算，刻意收得很紧（宁可漏判，也不替他瞎排）：
      ① 摘掉程度词/人称/同字词干扰后，句子里还剩生理状态词；
      ② 整句**一个行动词/事名都没有**；
      ③ 没有钟点、且句子很短。
    返回 True 时主链路会把这句话**强制当 chat 处理**——哪怕语义层判了 add_todo。
    """
    t = (text or "").strip()
    if not t or len(t) > _PHYSIO_MAX_LEN:
        return False
    if any(w in t for w in _PHYSIO_ACTION_WORDS):
        return False
    s = t
    for w in _PHYSIO_FALSE_FRIENDS + _PHYSIO_FILLER:
        s = s.replace(w, "")
    if not any(w in s for w in _PHYSIO_WORDS):
        return False
    return not _PHYSIO_CLOCK_RE.search(s)

# ── 样本库（③ 离线兜底）────────────────────────────────────────────────────
# 系统每成功处理一句学生的话，就把这句原话连同判定的意图存下来（自增长）。
# 下次碰到一句规则接不住的话，先来这儿做**模糊匹配**——命中就沿用那条意图。
# 它只能覆盖"说过的"，泛化不如语义层，但**零成本、离线可跑、且越用越准**，
# 同时还是语义层的缓存：LLM 判定过的说法存进来，下次连 API 都不用调。
_SAMPLES_FILE = "intent_samples.json"
_SAMPLES_MAX = 400          # 上限，免得无限膨胀成一个谁也读不完的垃圾堆
# 相似度阈值。中文短句的字符二元组 Dice 系数，实测：
#   同义改写（"我要去吃火锅" / "我想吃火锅"）≈ 0.5~0.7
#   无关两句（"我要去吃火锅" / "图书馆几点关门"）≈ 0.1~0.2
# 定 0.42 偏保守：宁可漏（往下走语义层），不可错（替学生办错事）。
_SIM_THRESHOLD = 0.42
# ★ 2026-09-30 补的"全命中"高阈：到了这个相似度才算"几乎是同一句话"，
#   这时候连**字段**（事名/时长/钟点）一起复用才安全。理由见 match_sample。
#   实测锚点：「我想去健身，帮我安排个时间」撞「…游泳…」= 0.73（必须落在半命中）；
#             长句只差一个字 ≈ 0.9（该算全命中）。
_SIM_FULL = 0.9
# 太短的话不做模糊匹配：字少的时候 Dice 会虚高（"加个" 能跟 "加个健身" 算到 0.5+），
# 一句话里少一个字意思就全变了，风险比收益大。
_MIN_MATCH_LEN = 4

# 内置种子：新装的实例也有几条例句可依。别在这里堆词——堆多了它就成了
# 又一张关键词表，违背这一层的初衷。放**句式样板**，剩下的交给相似度泛化。
_SEED_SAMPLES = [
    {"text": "我要平时去吃火锅，76分钟", "intent": INTENT_ADD_TODO,
     "title": "吃火锅", "minutes": 76, "day_hint": "工作日"},
    {"text": "我想去游泳，帮我安排个时间", "intent": INTENT_ADD_TODO,
     "title": "游泳", "minutes": 0, "day_hint": ""},
    {"text": "我打算找个空档练会儿吉他", "intent": INTENT_ADD_TODO,
     "title": "练吉他", "minutes": 0, "day_hint": ""},
    {"text": "把周四那个健身挪到周五", "intent": INTENT_RETIME,
     "title": "健身", "minutes": 0, "day_hint": ""},
    {"text": "卡片呢，怎么没弹出来", "intent": INTENT_FIND_CARD,
     "title": "", "minutes": 0, "day_hint": ""},
    {"text": "我都有啥待办来着", "intent": INTENT_LIST_TODO,
     "title": "", "minutes": 0, "day_hint": ""},
    {"text": "把课表整个清掉重来", "intent": INTENT_CLEAR_TIMETABLE,
     "title": "", "minutes": 0, "day_hint": ""},
    {"text": "把游泳标记完成", "intent": INTENT_DONE,
     "title": "游泳", "minutes": 0, "day_hint": ""},
]

_PUNCT_RE = re.compile(r"[\s，,。！!？?、；;：:~\-—『』「」《》\"'“”‘’()（）\[\]【】]")


def _norm(s: str) -> str:
    """归一化：去标点空格，只留可比的字面。"""
    return _PUNCT_RE.sub("", (s or "").strip()).lower()


def _bigrams(s: str) -> set:
    """字符二元组集合（"吃火锅" → {吃火, 火锅}）。单字句退化成它自己。"""
    s = _norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or ({s} if s else set())


def _dice(a: str, b: str) -> float:
    """Dice 系数：0 = 毫不相干，1 = 一字不差。"""
    A, B = _bigrams(a), _bigrams(b)
    if not A or not B:
        return 0.0
    return 2 * len(A & B) / (len(A) + len(B))


def _samples_path() -> str:
    """样本库落盘路径：**每次调用都重读环境变量**，不在导入时定死。

    跟 pending.py 同一个约定：测试里会连开好几个 sandbox()、每次换一个
    CAMPUSTIME_DATA_DIR，定死了就会串数据（上一个沙箱学的句子跑进下一个）。
    """
    base = os.environ.get("CAMPUSTIME_DATA_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "data"
    )
    return os.path.join(base, _SAMPLES_FILE)


def load_samples() -> list:
    """读出样本库（内置种子 + 运行期学到的）。读不到就只回种子，不报错。"""
    try:
        with open(_samples_path(), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [s for s in data if isinstance(s, dict) and s.get("text")]
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return list(_SEED_SAMPLES)


def _save_samples(samples: list) -> None:
    """写回磁盘。写失败不该让对话崩——内存里这一轮照样能用。"""
    try:
        path = _samples_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(samples, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def remember(text: str, intent: str, fields: dict | None = None) -> None:
    """把一句"系统判对、也办成了"的话记进样本库（人话：让它越用越懂你）。

    只在**真办成了**的时候调（出了卡、或者真写进了日程），
    别在"模型自由发挥了一句"之后调——那会把错误的意图学进去。
    """
    t = (text or "").strip()
    if not t or intent not in KNOWN_INTENTS or intent == INTENT_CHAT:
        return
    samples = load_samples()
    key = _norm(t)
    for s in samples:
        if _norm(s.get("text") or "") == key and s.get("intent") == intent:
            s["hits"] = int(s.get("hits") or 0) + 1
            s["at"] = time.time()
            _save_samples(samples)
            return
    item = {"text": t, "intent": intent, "at": time.time(), "hits": 1}
    # ⚠️ 记**钟点**（start/end），但**不记 date**：日期是相对"今天"算出来的，
    #    存进去下次读出来就是个错日子（今天学的"周四"到下周指的是另一天了）。
    #    day_hint（"周四"/"今天"）本身是相对说法，存它没问题。
    for k in ("title", "minutes", "day_hint", "module", "start", "end"):
        v = (fields or {}).get(k)
        if v:
            item[k] = v
    samples.append(item)
    # 超上限：按"命中次数少的、老的"先丢，把常用的留住
    if len(samples) > _SAMPLES_MAX:
        samples.sort(key=lambda s: (int(s.get("hits") or 0), float(s.get("at") or 0)),
                     reverse=True)
        samples = samples[:_SAMPLES_MAX]
    _save_samples(samples)


def match_sample(text: str) -> dict | None:
    """在样本库里模糊找一句最像的（人话：这句话以前是不是成功办过）。

    返回带 `source="sample"` 的意图字典，找不到返回 None（交给语义层）。
    """
    t = (text or "").strip()
    if len(_norm(t)) < _MIN_MATCH_LEN:
        return None
    best, best_score = None, 0.0
    for s in load_samples():
        st = s.get("text") or ""
        if len(_norm(st)) < _MIN_MATCH_LEN:
            continue
        score = _dice(t, st)
        if score > best_score:
            best, best_score = s, score
    if best is None or best_score < _SIM_THRESHOLD:
        return None
    # ★ 命中分两档（2026-09-30 修"张冠李戴"）：
    #   · **全命中**（≥ `_SIM_FULL`）：几乎一字不差 → 连**字段**一起复用，这才是真缓存；
    #   · **半命中**（够 0.42 但不到）：只是"像" → **字段一律不复用**，只借路线。
    #   为什么要分：模糊匹配拿字段是**会换掉学生要办的事**的。本机实测的惨案——
    #     「我想去健身，帮我安排个时间」撞上「我想去游泳，帮我安排个时间」(0.73)
    #       → 事名被照抄成「游泳」，卡上写着"要不要把游泳排进日程"；
    #     「我打算找个空档练会儿钢琴」撞上「…练会儿吉他」(0.82) → 「练吉他」。
    #   学生说了健身，系统回他游泳 —— 这比"没听懂"严重得多。
    #   模糊匹配只配定**路线**（module/intent），字段必须让模型现读（它还会顺手纠错别字）。
    full = best_score >= _SIM_FULL
    out = {"intent": best.get("intent"),
           "title": (best.get("title") or "") if full else "",
           "minutes": int(best.get("minutes") or 0) if full else 0,
           "day_hint": (best.get("day_hint") or "") if full else "",
           # 日期**永不缓存**：今天学的"周四"到下周就是另一个日子了。
           # 钟点（12:00）跟日期无关，可以存——所以 remember 记 start/end 但不记 date。
           "date": "",
           "start": (best.get("start") or "") if full else "",
           "end": (best.get("end") or "") if full else "",
           "confidence": round(best_score, 2), "source": "sample",
           "matched": best.get("text") or "",
           # 给调用方看"这次是整句复用还是只借了个路线"（排查 `/classify` 时一眼分明）
           "cache": "full" if full else "route_only",
           # 学的时候如果记下了 module 就用它，没记下就按意图推——
           # 类型判定跟意图一样，都得从这一层出来，调用方不用自己猜。
           "module": (best.get("module") or module_hint(best.get("intent")))}
    return out if out["intent"] in KNOWN_INTENTS else None


# ── 语义层（② LLM 兜底）────────────────────────────────────────────────────
# 给模型看的说明：**只让它读懂，不让它动手**。
# 反复强调"只输出 JSON / 不许自己发明"是因为它一旦自由发挥，
# 就会像以前那样回一句"已经帮你排好啦"——而日程里什么都没有。
#
# 2026-09-27 重做：**类型（module）也归这一层判**。
#   以前类型是 `router._QUICK_MAP` 那 50 多个 `if keyword in text` 说了算，
#   而"归哪个模块"和"想干什么"本来是同一件事的两面——分开判就会互相打架：
#   学生问「我要去哪里取快递」（在校园问答栏里），关键词表看见"取快递"就把话
#   塞给快递模块，加待办那条分支又是**不分模块**的，于是给他出了一张待办卡。
#   现在两件事一次问清：先分"这是问还是办"，再给 module 和 intent。
_MODULE_LINES = "\n".join(f"- {k}：{v}" for k, v in MODULE_MEANING.items())


def custom_service_lines() -> str:
    """把驿站**低代码建出来的服务**列进类型识别器的提示（每次现算，管理员随时会新加一项）。

    为什么必须现算：这些服务是运行时数据（`services.json`），写死在提示里就等于
    "只有建服务那天存在的那几项能被认出来"，那和低代码的意义正好相反。

    ⚠️ 内置那项（table=workorders）不列：它描述的是**已经实现的工单上报链路**，
    让模型去选它只会把「快递丢了」从工单卡拐到"登记一条"的卡上，两套台账不是一回事。
    服务名/触发词是模型生成的文本（已经过 `validate_service_def` 白名单，不带尖括号），
    进提示是安全的 —— 而且**管理员本来就是这个系统的可信配置方**：他能建服务，
    也就能影响这一档的分类，但他影响不到写库那条路（那条一个工具都没给模型）。
    """
    from app import store
    rows = [s for s in store.list_services()
            if str(s.get("table") or "") != "workorders" and s.get("id")]
    if not rows:
        return ""
    lines = []
    for s in rows:
        trig = "、".join(str(t) for t in (s.get("triggers") or [])[:4])
        fields = "、".join(str(f) for f in (s.get("collect_fields") or []))
        lines.append(f"- {store.custom_module(s['id'])}：{s.get('name') or ''}"
                     f"（学生会这么说：{trig or '（没给触发词）'}；要收的信息：{fields or '—'}）")
    return ("\n这些是**驿站管理员自己开的服务**，module 也可以原样填上面那一整串（别改写、别简写）：\n"
            + "\n".join(lines)
            + "\n学生是**要把一件事登记到这类服务**（丢东西要登记、东西坏了要报修）时，"
              "module 填那串 `custom:...`、intent 填 `custom_record`；"
              "他只是在**问**（失物去哪领/几点办公）就照旧 intent=`chat`。\n")


def _intent_system() -> str:
    """类型识别器的系统提示。**每次调用现算**，因为里面带着基准日期。

    为什么这里也要注日期：输出 schema 里有一个 `date` 字段（YYYY-MM-DD），
    而 `to_canonical` 会把语义层给的 date 拼回规范句（见本文件 617 行附近）——
    模型不知道今天几号，那个字段就只能靠训练数据里"大概哪天"编，
    编出来的日子会一路进到提案里。聊天那边"今天几号"答错至少还只是难看，
    这一路错了是**把事排到错的日子**。
    """
    now = clock.now()
    today = now.date()
    # 星期几那份表只在 planner 里定义一份（红线 11b）。这里**函数内导入**：
    # planner 自己也在函数里 import 本模块（`looks_like_question`），
    # 顶层互引会变成导入门环绕不过去的那一类。
    from app.modules.planner import DAY_NAMES
    anchor = (f"\n【现在的真实时间】{today.isoformat()} "
              f"{DAY_NAMES.get(today.isoweekday(), '')} {now.strftime('%H:%M')}\n"
              "句子里的「今天/明天/后天/周几」都按这一行换算成具体日子；"
              "换算不出来 `date` 就留空，**不许编一个日子填进去**。\n")
    return f"""你是校园时间管家的**类型与意图识别器**，只做一件事：把学生这句话归类。
{anchor}
重要：你**不负责安排时间、不负责写日程、也不负责回答**，那些由系统另做。
你只输出两样：这句话归哪个类型管（module）、他想干什么（intent）。

可选 module（**只能**从这里挑一个，不许自造 —— 下面「驿站自己开的服务」那一组也算在这个集合里）：
{_MODULE_LINES}
{custom_service_lines()}
可选 intent（**只能**从这里挑一个，不许自造）：
- add_todo：想把一件事**排进日程/待办**（说没说时间都算，比如"我想去撸串""帮我记一下交电费"）
- remove_todo：想删掉一条已有的待办
- list_todo：想看看自己有哪些待办
- find_card：在找刚才那张确认卡片/弹窗（"卡片呢""怎么没弹出来"）
- retime_todo：想把已经排好的某件事换个时间
- done_todo：想把一条已有的待办标记为**已完成**（"把游泳标记完成""勾掉交电费""游泳做完了"），**不是删除、也不是新增**，module 一律给 planner
- clear_timetable：想清空课表
- custom_record：想把一件事**登记到驿站开的某项服务**里（丢了东西要登记、东西坏了要报修…）。
  这一条**只有 module 填了那一串 `custom:...` 才算数**；module 是 faq/别的，就说明你没听懂归谁管，改填 chat
- chat：以上都不是（闲聊、问校园规定、查课表、查快递、查外卖…）

判断要领（这几条是**闸门**，请当硬规则执行）：
- **第一步先分"问"还是"办"**：学生在**问**（…在哪 / 几点 / 怎么走 / 有哪些 / 是不是 / 能不能 / 有没有）
  → intent 一律 `chat`，module 按**问的内容**给（问规定地点流程→faq；问自己的快递→express；
  问自己的外卖→takeout；问课表/什么时候没课→schedule）。
  **问句绝不算 add_todo**——哪怕句子里出现了"取快递""安排""预约"这种词。
- **感叹、心情、日常问候、生理状态都不是 add_todo**（2026-09-30 补）：
  `好累啊`、`今天好热`、`中午吃什么`、`我饿了`、`我困了`、`我累了`
  → 一律 intent=`chat`，module 给 `faq`。
  学生说自己饿了/困了/累了，是在**表达状态**，不是在下达指令——
  "他想吃饭"是你的猜测，**没有他的话就不许替他排**。
- **只有学生真的想把一件事排进日程**（"帮我安排…""加个…""记一下我要…"）才算 add_todo，module 给 `planner`。
- remove_todo / list_todo / retime_todo / clear_timetable 一律 module 给 `planner`。
- 拿不准时：intent 选 `chat`、module 选 `faq`。系统会照常答他一句，**不会替他办错事**。

**错别字（2026-09-30 补，学生报障原话：「没有修改错别字」）**：
学生是手机/电脑上手打的，笔画相近、输入法选错字很常见。看到明显笔误时，
**先按最可能的意思理解，再填字段**，不要把错字原样抄进 title：
- 「中文12点的车」的「中文」多半是「中午」→ title 给`坐车`（不是`中文的车`），start 给 12:00
- 「下午三点的会义」的「会义」多半是「开会」→ title 给`开会`
- 「把游永删了」的「游永」多半是「游泳」→ title 给`游泳`
拿不准那个字该是什么，就**把可疑的那截丢掉**（宁可短一点），也别把一串不通顺的字当事情名。

**title 里不要混时间**：title 只写"要做的这件事叫什么"（两到六个字）。
「中文12点的车」→ title 给`坐车`或`车`，`12点` 属于 start，不属于 title。
「明天上午十点去交电费」→ title 给`交电费`，时间全放 day_hint/start。

只输出一个 JSON，不要任何解释文字：
{{"module":"...","intent":"...","title":"要做的事，两到六个字，没有就空","minutes":0,"day_hint":"今天/明天/周一/工作日/周末/2026-09-30，没有就空","date":"YYYY-MM-DD，没有就空","start":"HH:MM，没有就空","end":"HH:MM，没有就空","confidence":0.0}}

confidence 是你对自己判断的把握（0~1）。"""


# 判定层的两根预算（2026-10-14 刀 3 · A+B）。数字来自 `app/data/llm_usage.jsonl` 里
# **882 笔真打到上游且成功**的「内部:语义判定」（剔掉测试假货写的那些 0-token 笔）：
#   latency_ms       p50 4.2s / p90 6.0s / p95 6.5s / 最长 9.1s —— **87% 超过 2.5 秒**
#   completion_tokens p50 43 / p90 57 / p99 86 / 最大 166
# 据此两条看着合理的"优化"都不成立：
#   · 超时收到 2.0~2.5s ≠ 提速，是**静默作废 87% 的判定**、让它们掉回关键词表；
#   · 预算收到 64（施工单按"合法输出约 38 token"估的）会硬截掉 **25 笔 / 2.8%** 的正常输出。
# 所以取：超时 6 秒 —— 只砍最慢的 10.3%，同时终结"这里原来根本没超时、最坏占满客户端 30 秒"；
# 预算 128 —— p99 之上留一半余量，只截真正跑偏的 0.2%，它是安全网和省钱阀，**不是延迟杠杆**。
# 语义不变：超时 = 跟"模型挂了"同一条路 —— 返回 None，让上层掉回规则/兜底。
CLASSIFY_TIMEOUT = 6.0
CLASSIFY_MAX_TOKENS = 128

# #127/A5：判定层优先用 JSON mode；上游不认（部分学生自带的地址）就关掉，
# 退回"纯提示词 + 正则抠 JSON"的老路。进程级记住，别每句都先撞一次 400。
_JSON_MODE_BROKEN = False


async def classify_with_llm(text: str, history: list | None = None,
                            override: dict | None = None,
                            client=None) -> dict | None:
    """问一次大模型：这句话归哪个类型、想干什么？（人话：让模型替关键词表把话听懂）

    **它拿不到任何写库接口，也碰不到排期算法**——返回的只是一串字段，
    真正的查空档/出卡/写库在 planner.py 里，跟模型无关。

    `override` 是学生端自己填的 API 配置（原样透传给客户端）；
    `client` 允许调用方传一个现成的客户端（router 用，省得重复构造）。

    没配 key、调不通、吐的不是 JSON、intent 不在白名单、把握太低 → 一律返回 None，
    让调用方照旧往下走（宁可漏判，不可替学生办错事）。
    """
    t = (text or "").strip()
    if not t:
        return None
    try:
        from app.config import get_llm_config
        from app.llm.gateway import ModelGateway
        if not (get_llm_config(override=override).get("api_key") or "").strip():
            return None          # 没 key → 这一层不生效，样本库照旧兜
        # 走网关而不是直接 new 客户端：全项目只有网关这一个出口，
        # 这样"换了哪家模型、花了多少 token"在管理台都看得见。
        # user 记功能名（这里是内部判定，不是某个学生在提问）。
        gateway = ModelGateway(user="内部:语义判定", override=override, client=client)
    except Exception:
        return None

    # 带上一两句最近的话：学生上一轮说"我想去吃火锅"、这一轮说"就周四吧"，
    # 光看这一句模型也猜不出来。只带最近 4 条，别把整个历史都塞进去。
    tail = [m for m in (history or []) if isinstance(m, dict)][-4:]
    msgs = [{"role": "system", "content": _intent_system()}]
    for m in tail:
        role = m.get("role") if m.get("role") in ("user", "assistant") else "user"
        content = (m.get("content") or "").strip()
        if content:
            msgs.append({"role": role, "content": content[:200]})
    if not any(m["content"] == t for m in msgs[1:] if m["role"] == "user"):
        msgs.append({"role": "user", "content": t})

    global _JSON_MODE_BROKEN
    rf = None if _JSON_MODE_BROKEN else {"type": "json_object"}
    try:
        # 判定这一层拿不到任何写库接口，所以"超时"不需要任何保证一致性：
        # 超时与"模型挂了"走同一条路 —— 抛出来被下面 `except Exception` 兜住 → 回 None。
        reply = await asyncio.wait_for(
            gateway.chat(msgs, override=override, max_tokens=CLASSIFY_MAX_TOKENS,
                         response_format=rf),
            timeout=CLASSIFY_TIMEOUT,
        )
    except Exception as e:
        # 上游不认 response_format（部分学生自带地址）→ 关掉它，退回老路再问一次。
        # 只对"上游/格式"两类重试；auth / 超时 / 限流重试也是同一个结果，直接放弃。
        if rf is None or getattr(e, "kind", "") not in ("upstream", "bad_format"):
            return None
        _JSON_MODE_BROKEN = True
        try:
            reply = await asyncio.wait_for(
                gateway.chat(msgs, override=override, max_tokens=CLASSIFY_MAX_TOKENS),
                timeout=CLASSIFY_TIMEOUT,
            )
        except Exception:
            return None

    raw = (reply or {}).get("content", "") if isinstance(reply, dict) else str(reply)
    m = re.search(r"\{[^{}]*\}", raw or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    intent = (data.get("intent") or "").strip()
    if intent not in KNOWN_INTENTS:
        return None                       # 模型自造了一个意图 → 不认，当没听懂
    try:
        conf = float(data.get("confidence") or 0)
    except (TypeError, ValueError):
        conf = 0.0
    if conf < 0.6:
        return None                       # 它自己都没把握，就别替学生做主
    try:
        minutes = int(data.get("minutes") or 0)
    except (TypeError, ValueError):
        minutes = 0

    # 类型：白名单之外的一律不认（模型偶尔会顺着"卡"字想成校园卡、给出个野模块名），
    # 这时**按意图推一个**——加待办必归 planner，纯 chat 才回落到 faq。
    module = (data.get("module") or "").strip()
    if not module_ok(module):
        module = module_hint(intent)
    # ★ 低代码那条intent 必须**绑到一个真实存在的服务**上才作数：
    #   模型给了 custom_record 却配了个不存在的 service_id（或给了 faq）→ 整条丢弃。
    #   丢弃的意思就是"这一档没结论"，调用方照旧往下走 —— 宁可漏判，不替学生办错事（红线 3）。
    #   为什么单独钉这一条：`custom:<任意串>` 长得太像合法值，只校验前缀等于没校验。
    if intent == INTENT_CUSTOM_RECORD:
        from app import store
        if store.service_of_module(module) is None:
            return None

    title = (data.get("title") or "").strip()
    # 「我要去吃火锅」→ title 得真像一件事才行。模型偶尔会把"吃火锅"写成
    # "去吃火锅一顿"或者干脆把整句抄回来，这道闸门沿用 planner 的判真逻辑，
    # 判不过就当没读到标题（由下面的解析照旧处理），**不硬塞一个怪名字进卡片**。
    if intent == INTENT_ADD_TODO and title:
        try:
            from app.modules.planner import _pick_title, looks_like_thing
            cleaned = _pick_title(title)
            if cleaned and cleaned != "待办" and looks_like_thing(cleaned):
                title = cleaned
            else:
                title = ""
        except Exception:
            title = ""

    return {
        "module": module, "intent": intent, "title": title, "minutes": minutes,
        "day_hint": (data.get("day_hint") or "").strip(),
        "date": (data.get("date") or "").strip(),
        "start": (data.get("start") or "").strip(),
        "end": (data.get("end") or "").strip(),
        "confidence": round(conf, 2), "source": "llm",
    }


async def classify(text: str, history: list | None = None,
                   override: dict | None = None) -> dict | None:
    """判定层的**统一入口**（人话：这句话归哪个类型、想干什么，一趟问出来）。

    顺序是"**语义优先、关键词兜底**"，这是 2026-09-27 那次重做的要点：
      ① 样本库：历史真办成功过的说法做模糊匹配   ← 零成本、离线可跑，兼作 ② 的缓存
      ② 语义层：问一次 LLM（只读分类）          ← 要花一次调用，没配 key 自动跳过
    两道都没定 → None。调用方自己决定怎么兜（router 会退到关键词表，
    main.py 会退回"原来那条确定性分支"，**行为不倒退**）。

    ⚠️ 样本库那一档**分两种命中**（2026-09-30 修），别当成"命中就完事"：
      · **全命中**（几乎一字不差，`cache="full"`）→ 字段可信，直接返回，不花 API；
      · **半命中**（只是"像"，`cache="route_only"`）→ **只借 module/intent**。
        要事名的意图（加/删/改/完成）**继续问模型**——模糊匹配会张冠李戴
        （「我想去健身…」被句子里的"游泳"顶掉，见 `match_sample` 的注释）；
        不吃事名的意图（列待办/找卡片/清课表）本来就不需要字段，半命中直接用。
        模型不可用（没 key / 调不通）时退回半命中，字段本来就是空的 ——
        落回规则层解析，跟"没有样本库"时一模一样，**不倒退**。

    返回的字典里 `module` 和 `intent` 都是**已经验过白名单**的，拿来即用。
    """
    hit = match_sample(text)
    if hit and (hit.get("cache") == "full" or hit.get("intent") in _FIELDLESS_INTENTS):
        return hit
    sem = await classify_with_llm(text, history, override=override)
    if sem:
        return sem
    # 半命中 + 模型不可用 → 只交路线（字段本就是空的），让调用方照旧往下走
    return hit


async def understand(text: str, history: list | None = None,
                     override: dict | None = None) -> dict | None:
    """`classify` 的别名（保留旧名字，老调用点不用改）。"""
    return await classify(text, history, override=override)


def to_canonical(text: str, sem: dict | None) -> str:
    """把语义层读出来的字段，拼回一句**解析器认得的规范话**。

    为什么不直接拿字段去构造卡片：planner.py 里那套
    `parse_add_todo` / `todo_mode_proposal` / `candidate_slots` 已经把
    "抠标题、认日期、认时长、认平时周末、查空档"全做对了，抄第二份迟早走样。
    所以这里把语义层当一个**翻译器**：口语 → 规范写法，再喂给老解析器。

    例：{"intent":"add_todo","title":"吃火锅","minutes":76,"day_hint":"工作日"}
        → "加个吃火锅，76分钟，工作日"
    """
    if not sem:
        return text
    bits = []
    title = (sem.get("title") or "").strip()
    if title:
        bits.append(f"加个{title}")
    minutes = int(sem.get("minutes") or 0)
    if minutes > 0:
        bits.append(f"{minutes}分钟")
    date = (sem.get("date") or "").strip()
    if date:
        bits.append(date)
    elif (sem.get("day_hint") or "").strip():
        bits.append(sem["day_hint"].strip())
    start = (sem.get("start") or "").strip()
    end = (sem.get("end") or "").strip()
    # ⚠️ 2026-09-30 修：原来只有 `start and end` 同时存在才拼。
    #    可学生十有八九只说一个起点（「中文12点的车」→ start=12:00、end 空），
    #    这一条把整个钟点**悄悄丢掉**：bits 变成空的 → 规范话退回原话 →
    #    模型明明读懂了 12 点，最后还是靠规则层去抠，标题就抠成了「中文的车」。
    #    end 缺失时由 planner 按默认时长补，不在这儿替它编。
    if start and end:
        bits.append(f"{start}-{end}")
    elif start:
        bits.append(start)
    if not bits:
        return text
    return "，".join(bits)
