# -*- coding: utf-8 -*-
"""评委演示数据：把一套合成课表 + 5 条待办装进某个演示学生。

用法（在项目根目录执行）：

    python samples/judge-demo/load.py                 # 装到 admin1
    python samples/judge-demo/load.py --student admin2
    python samples/judge-demo/load.py --reset         # 还原最近一次装载之前的文件
    python samples/judge-demo/load.py --data-dir D:/tmp/data   # 自测用

这套数据是**合成演示**：课程与待办都是通用示例，不含真实用户信息；
日期按运行当天推算，过多久复现都不会变成一堆过期的事。
⚠️ 不会随登录自动装 —— 必须显式跑这一条（#35：新账号就该是空库）。
"""
import argparse
import datetime
import json
import os
import shutil
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DEMO_JSON = os.path.join(HERE, "demo_state.json")
BAK_MARK = ".bak-judge-demo-"
MANIFEST = ".judge-demo-manifest.json"


def _now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _backup(path: str):
    """同目录留一份带时间戳的副本；原文件不存在就不建备份。"""
    if not os.path.exists(path):
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = f"{path}{BAK_MARK}{stamp}"
    n = 1
    while os.path.exists(bak):
        bak = f"{path}{BAK_MARK}{stamp}-{n}"
        n += 1
    shutil.copy2(path, bak)
    return bak


def _student_paths(data_dir: str, student: str):
    tdir = os.path.join(data_dir, "student", student)
    return os.path.join(tdir, "timetable.json"), os.path.join(tdir, "todos.json")


def do_load(data_dir: str, student: str) -> int:
    demo = _read_json(DEMO_JSON, None)
    if not demo:
        print("读不到演示数据：", DEMO_JSON)
        return 2
    today = datetime.date.today()
    todos = []
    for t in demo.get("todos", []):
        date = (today + datetime.timedelta(days=int(t.get("day_offset", 0)))).isoformat()
        item = {
            "id": uuid.uuid4().hex[:8],
            "title": t["title"],
            "date": date,
            "start": t["start"],
            "end": t["end"],
            "note": t.get("note", ""),
            "category": t.get("category", ""),
            "status": "planned",
            "created_at": _now(),
        }
        repeat = t.get("repeat", "")
        if repeat == "daily":
            item["repeat"] = repeat
            item["done_dates"] = []
        todos.append(item)
    timetable = {"updated_at": _now(), "courses": demo.get("timetable", {}).get("courses", [])}

    tpath, dpath = _student_paths(data_dir, student)
    tdir = os.path.dirname(tpath)
    files = {}
    for path in (tpath, dpath):
        existed = os.path.exists(path)
        bak = _backup(path)
        files[os.path.basename(path)] = {
            "existed": existed,
            "backup": os.path.basename(bak) if bak else "",
        }
    _write_json(tpath, timetable)
    _write_json(dpath, {"todos": todos})
    # 清单记下“装之前每个文件在不在、备份叫什么”——reset 才能把“装载时新建的文件”也还原掉。
    _write_json(os.path.join(tdir, MANIFEST), {"files": files})
    print(f"已装载：{student} 课表 {len(timetable['courses'])} 门 / 待办 {len(todos)} 条（日期按今天推算）")
    backups = [os.path.join(tdir, v["backup"]) for v in files.values() if v["backup"]]
    if backups:
        print("装载前的文件已备份：")
        for b in backups:
            print("  " + b)
    print("刷新学生端页面即可；不用重启服务。")
    return 0


def do_reset(data_dir: str, student: str) -> int:
    """还原装载前的状态：有备份的还原，装载时新建的文件删掉；从没装载过就不动。"""
    tpath, _ = _student_paths(data_dir, student)
    tdir = os.path.dirname(tpath)
    manifest_path = os.path.join(tdir, MANIFEST)
    manifest = _read_json(manifest_path, None)
    if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), dict):
        print("没有找到本脚本的装载记录，未改动任何文件。")
        return 0
    restored, removed = [], []
    for name, info in (manifest.get("files") or {}).items():
        path = os.path.join(tdir, name)
        bak_name = (info or {}).get("backup") or ""
        bak = os.path.join(tdir, bak_name) if bak_name else None
        if bak and os.path.exists(bak):
            shutil.copy2(bak, path)
            os.remove(bak)
            restored.append(path)
        elif not (info or {}).get("existed"):
            # 装载前这个文件不存在 → 装载时是我们新建的，删掉才算还原
            if os.path.exists(path):
                os.remove(path)
                removed.append(path)
    os.remove(manifest_path)
    if restored:
        print("已还原装载前的文件：")
        for p in restored:
            print("  " + p)
    if removed:
        print("已删除装载时新建的文件（装载前本来没有）：")
        for p in removed:
            print("  " + p)
    if not restored and not removed:
        print("装载记录里没有需要还原的内容。")
    print("刷新学生端页面即可。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="装/还原评委演示数据（合成，非真实用户数据）")
    ap.add_argument("--student", default="admin1", help="演示学号（默认 admin1）")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "app", "data"),
                    help="数据目录（默认仓库里的 app/data）")
    ap.add_argument("--reset", action="store_true", help="还原最近一次装载之前的文件")
    args = ap.parse_args()
    if args.reset:
        return do_reset(args.data_dir, args.student)
    return do_load(args.data_dir, args.student)


if __name__ == "__main__":
    raise SystemExit(main())
