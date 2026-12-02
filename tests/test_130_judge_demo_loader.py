# -*- coding: utf-8 -*-
"""#130：评委演示数据（samples/judge-demo）——合成、按当天推日期、可还原。

三批：
  A 装载：只写 student/<sid>/timetable.json 与 todos.json；课程 7 门、待办 5 条；
          日期按“今天”推算；daily 待办带 repeat/done_dates；原文件先备份。
  B 还原：--reset 只还原本脚本做的备份并消费备份；没有备份时什么都不动。
  C 口径：数据/文档都明确写“合成、不是真实用户数据”；装载不随登录自动触发。
"""
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _harness import Checker, title  # noqa: E402

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJ_DIR = os.path.dirname(TESTS_DIR)
LOADER = os.path.join(PROJ_DIR, "samples", "judge-demo", "load.py")
DEMO = os.path.join(PROJ_DIR, "samples", "judge-demo", "demo_state.json")

ORIG_TT = {
    "updated_at": "2026-01-01 00:00:00",
    "courses": [{"day": 6, "start": "09:00", "end": "10:00", "course": "原课表", "location": "原教室"}],
}
ORIG_TODOS = {
    "todos": [{
        "id": "orig0001", "title": "原来的待办", "date": "2026-01-01",
        "start": "08:00", "end": "09:00", "note": "", "category": "",
        "status": "planned", "created_at": "2026-01-01 00:00:00",
    }]
}


def _run(*args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, LOADER, *args], cwd=PROJ_DIR,
                          capture_output=True, text=True, encoding="utf-8", env=env)


def _seed(root, sid="admin1"):
    folder = os.path.join(root, "student", sid)
    os.makedirs(folder, exist_ok=True)
    for name, data in (("timetable.json", ORIG_TT), ("todos.json", ORIG_TODOS)):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def batch_a_load():
    c = Checker()
    title("A. 装载：只写学生自己的课表/待办，日期按今天推算")
    root = tempfile.mkdtemp(prefix="ct-demo-load-")
    try:
        _seed(root)
        r = _run("--data-dir", root, "--student", "admin1")
        c.check("A1 装载成功（退出码 0）", r.returncode == 0, (r.stdout or r.stderr)[-120:])
        tdir = os.path.join(root, "student", "admin1")
        tt = _read(os.path.join(tdir, "timetable.json"))
        td = _read(os.path.join(tdir, "todos.json"))["todos"]
        c.check("A2 课表 7 门，字段是 day/start/end/course/location",
                len(tt.get("courses", [])) == 7
                and set(tt["courses"][0]) == {"day", "start", "end", "course", "location"})
        today = __import__("datetime").date.today()
        dates = sorted(t["date"] for t in td)
        want = sorted((today + __import__("datetime").timedelta(days=d)).isoformat()
                      for d in (0, 1, 2, 3, 4))
        c.check("A3 待办 5 条，日期是今天 +0/+1/+2/+3/+4（不是写死的某年某月）",
                len(td) == 5 and dates == want, str(dates))
        daily = [t for t in td if t.get("repeat") == "daily"]
        c.check("A4 每天背单词是 daily 且带 done_dates=[]（勾今天不会把明天弄丢）",
                len(daily) == 1 and daily[0].get("title") == "背单词"
                and daily[0].get("done_dates") == [])
        c.check("A5 其余 4 条不写 repeat（一次性待办不冒充习惯）",
                len([t for t in td if not t.get("repeat")]) == 4)
        c.check("A6 只写学生自己的两个文件（不碰全局 workorders/services/uploads）",
                not any(os.path.exists(os.path.join(root, n))
                        for n in ("workorders.json", "services.json", "uploads.json")))
        baks = glob.glob(os.path.join(tdir, "*.bak-judge-demo-*"))
        c.check("A7 装载前先备份原文件（两份都在）", len(baks) == 2, str(len(baks)))
        c.check("A8 装载时写下清单（reset 靠它判断哪些文件是这次新建的）",
                os.path.exists(os.path.join(tdir, ".judge-demo-manifest.json")))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return c.summary("A 批（装载）")


def batch_b_reset():
    c = Checker()
    title("B. 还原：只还原本脚本的备份；没备份就不动别人的数据")
    root = tempfile.mkdtemp(prefix="ct-demo-reset-")
    try:
        _seed(root)
        _run("--data-dir", root, "--student", "admin1")
        r = _run("--data-dir", root, "--student", "admin1", "--reset")
        tdir = os.path.join(root, "student", "admin1")
        tt = _read(os.path.join(tdir, "timetable.json"))
        td = _read(os.path.join(tdir, "todos.json"))
        c.check("B1 --reset 成功（退出码 0）", r.returncode == 0, (r.stdout or r.stderr)[-120:])
        c.check("B2 课表还原成装载前那份", tt == ORIG_TT)
        c.check("B3 待办还原成装载前那条", td == ORIG_TODOS)
        c.check("B4 备份用过即删（不堆 .bak / 清单）",
                not glob.glob(os.path.join(tdir, "*.bak-judge-demo-*"))
                and not os.path.exists(os.path.join(tdir, ".judge-demo-manifest.json")))
        r2 = _run("--data-dir", root, "--student", "admin1", "--reset")
        c.check("B5 再跑一次 reset：没有备份就不改动（文件仍是原内容）",
                r2.returncode == 0 and _read(os.path.join(tdir, "timetable.json")) == ORIG_TT
                and _read(os.path.join(tdir, "todos.json")) == ORIG_TODOS)
        empty = tempfile.mkdtemp(prefix="ct-demo-empty-")
        try:
            r3 = _run("--data-dir", empty, "--student", "admin1", "--reset")
            leftover = glob.glob(os.path.join(empty, "student", "**", "*.json"), recursive=True)
            c.check("B6 空目录上 reset 不凭空造文件（也不会误删）",
                    r3.returncode == 0 and not leftover)
        finally:
            shutil.rmtree(empty, ignore_errors=True)

        # 装载前只有课表、没有 todos.json：reset 必须把“装载时新建的 todos”删掉才算还原
        root2 = tempfile.mkdtemp(prefix="ct-demo-created-")
        try:
            folder = os.path.join(root2, "student", "admin1")
            os.makedirs(folder)
            with open(os.path.join(folder, "timetable.json"), "w", encoding="utf-8") as f:
                json.dump(ORIG_TT, f, ensure_ascii=False)
            _run("--data-dir", root2, "--student", "admin1")
            dpath = os.path.join(folder, "todos.json")
            c.check("B7 装载前没有 todos.json → 装载后有 5 条", os.path.exists(dpath)
                    and len(_read(dpath)["todos"]) == 5)
            _run("--data-dir", root2, "--student", "admin1", "--reset")
            c.check("B8 reset 删掉装载时新建的 todos，并把课表还原",
                    not os.path.exists(dpath)
                    and _read(os.path.join(folder, "timetable.json")) == ORIG_TT)
        finally:
            shutil.rmtree(root2, ignore_errors=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return c.summary("B 批（还原）")


def batch_c_wording():
    c = Checker()
    title("C. 口径：合成、非真实用户数据；不随登录自动装")
    demo = _read(DEMO)
    note = demo.get("note", "")
    c.check("C1 数据文件自带“合成 / 不含真实用户信息”的说明",
            "合成" in note and "不含真实用户信息" in note)
    folder_readme = open(os.path.join(PROJ_DIR, "samples", "judge-demo", "README.md"),
                         encoding="utf-8").read()
    c.check("C2 目录 README 写明 load/reset 与“不是真实用户数据”",
            "load.py" in folder_readme and "--reset" in folder_readme
            and "不是真实用户数据" in folder_readme)
    root_readme = open(os.path.join(PROJ_DIR, "README.md"), encoding="utf-8").read()
    c.check("C3 根 README 的 10 分钟指南给出这条命令并标注合成",
            "samples/judge-demo/load.py" in root_readme and "合成" in root_readme)
    src = open(LOADER, encoding="utf-8").read()
    c.check("C4 装载脚本必须显式执行（有 __main__ 入口，不挂在登录/启动上）",
            'if __name__ == "__main__":' in src and "raise SystemExit(main())" in src
            and "自动装" in src)
    c.check("C5 只认两个写入口（timetable.json / todos.json），不碰别的账",
            src.count('"timetable.json"') >= 1 and src.count('"todos.json"') >= 1
            and "workorders" not in src and "services.json" not in src
            and "uploads.json" not in src)
    return c.summary("C 批（口径）")


def main():
    code = 0
    ran = 0
    for label, fn in (("A 批（装载）", batch_a_load),
                      ("B 批（还原）", batch_b_reset),
                      ("C 批（口径）", batch_c_wording)):
        ran += 1
        try:
            rc = fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            print(f"  \u274c {label} 崩了：{type(e).__name__}: {e}")
            rc = 1
        code = code or rc
    assert ran == 3, f"只跑了 {ran}/3 批"
    print("\n退出码：", code)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
