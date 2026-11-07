"""同一知识点存成两条缓存（第二条叫「自定义动画」）的回归（offscreen）

2026-11-07 实报：从「历史成果」载入某个知识点的旧稿后接着生成第二版，
缓存里多出一条标题为「自定义动画」的条目 —— 因为它载入时没把对话主题
锚到该知识点上，生成时标题取不到，一路退到兜底名，而兜底名进了缓存键。
"""
import os
import pathlib
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJ = str(pathlib.Path(__file__).resolve().parents[1])
sys.path.insert(0, PROJ)

from PySide6.QtWidgets import QApplication, QListWidgetItem  # noqa: E402

from app.core import cache  # noqa: E402

# 缓存目录换成临时目录：别动用户真身缓存
cache.CACHE_DIR = pathlib.Path(tempfile.mkdtemp(prefix="mv_cache_"))
cache.ensure_dir()

from app.ui.main_window import MainWindow  # noqa: E402

ok = []
app = QApplication([])
w = MainWindow()
w.show()
app.processEvents()

# 生成链路换成"立刻成功"，不碰网络、不写版本快照
CODE_V1 = "from manim import *\n\n\nclass KP_v1(Scene):\n    def construct(self):\n        pass\n"
CODE_V2 = "from manim import *\n\n\nclass KP_v2(Scene):\n    def construct(self):\n        pass\n"
_generated = {"code": CODE_V1}


def fake_run(worker, on_done, on_fail, *a, **kw):
    code = _generated["code"]
    on_done(code, "KP_fake")


w._run_worker = fake_run
w._snapshot = lambda *a, **k: None

KP = [{"title": "三角函数与反三角函数", "description": "单位圆讲法", "level": "高中"}]
w.knowledge_points = list(KP)
w.point_list.clear()
for k in KP:
    QListWidgetItem(k["title"], w.point_list)

TITLE = "三角函数与反三角函数"

# ---------- 1) 兜底：没有任何"当前主题"线索时，才允许返回空（上层用自定义动画） ----------
w.chat_topic = ""
w.current_point_title = ""
w.point_list.clearSelection()
w.point_list.setCurrentRow(-1)
title, desc, level = w._generate_subject()
assert title == "", f"无任何线索时应返回空标题，实际：{title!r}"
ok.append("无主题无选中时标题为空（由上层兜底）")

# ---------- 2) 编辑器里载着某知识点的脚本时，标题不能掉成空 ----------
w.current_point_title = TITLE
w.chat_plan = "单位圆讲法的清单"
title, desc, level = w._generate_subject()
assert title == TITLE, f"应沿用编辑器里那支脚本的知识点名，实际：{title!r}"
assert desc == "单位圆讲法的清单", desc
ok.append("载入旧稿后接着生成，标题沿用该知识点")

# ---------- 3) 同一知识点生成两版：缓存只留一条，且标题正确 ----------
w.chat_topic = TITLE
w.chat_plan = "第一版清单"
w.on_generate()
entries = cache.all_entries()
assert len(entries) == 1, [e.title for e in entries]
assert entries[0].title == TITLE, entries[0].title
first_script = entries[0].load_code()

_generated["code"] = CODE_V2
w.chat_plan = "第二版清单"
w.on_generate()
entries = cache.all_entries()
assert len(entries) == 1, f"同一知识点生成第二版不该多出一条：{[e.title for e in entries]}"
assert entries[0].title == TITLE, entries[0].title
assert entries[0].load_code() == CODE_V2, "缓存脚本应更新为第二版"
assert entries[0].load_code() != first_script
assert "第二版清单" in entries[0].load_plan()
ok.append("同一知识点生成第二版：覆盖同一条缓存，不新增条目")

# ---------- 4) 历史成果载入后，对话主题跟着锚过去 ----------
w.chat_topic = ""
w.current_point_title = ""
w.chat_plan = ""
w._reset_chat(greeting=False)
w._refresh_history()
assert w.history_list.count() >= 1, "历史列表应能读到刚写的那条"
item = w.history_list.item(0)
w._on_history_activated(item)
assert w.chat_topic == TITLE, f"载入历史后对话主题应切到该知识点，实际：{w.chat_topic!r}"
assert w.chat_plan.strip(), "载入历史应把当初的清单摆出来"
ok.append("从历史成果载入：对话主题自动锚到该知识点")

# ---------- 5) 载入历史后直接生成：不得再造一条「自定义动画」 ----------
before = len(cache.all_entries())
_generated["code"] = CODE_V1
w.on_generate()          # 这一步在修复前会写成「自定义动画」
entries = cache.all_entries()
assert len(entries) == before, f"不该新增条目：{before} → {[e.title for e in entries]}"
assert all(e.title != "自定义动画" for e in entries), [e.title for e in entries]
assert entries[0].title == TITLE, entries[0].title
ok.append("载入历史后直接生成：仍是原知识点，不再出现「自定义动画」")

# ---------- 6) 空标题传进 _start_generate 也不会写成「自定义动画」 ----------
w.current_point_title = TITLE
w._start_generate("", "清单", "")
assert w.current_point_title == TITLE, w.current_point_title
ok.append("空标题兜底到当前知识点，而不是「自定义动画」")

# ---------- 7) 新建对话放下"当前在做哪支脚本"，新话题不被旧知识点接走 ----------
w.current_point_title = TITLE
w._start_new_chat()
assert w.current_point_title == "", "新建对话后应清空当前知识点名"
assert w.chat_topic == "", w.chat_topic
title, _, _ = w._generate_subject()
assert title == "", f"新对话不该继承上一个知识点，实际：{title!r}"
ok.append("新建对话清空当前知识点，避免新话题被旧名接走")

# ---------- 8) 历史遗留的兜底名，能改名挂回正确知识点（顺手合并） ----------
junk = cache.save("math", "自定义动画", "", CODE_V2, scene_name="KP_fake")
assert junk is not None
assert len(cache.all_entries()) == 2, [e.title for e in cache.all_entries()]
assert cache.retitle(junk.key, TITLE) is True
titles = [e.title for e in cache.all_entries()]
assert titles == [TITLE], titles                       # 两条合并成一条
merged = cache.all_entries()[0]
assert merged.load_code() == CODE_V2, "合并后脚本应是改名那条的"
assert cache.retitle(merged.key, "   ") is False, "空名字应拒绝"
ok.append("「自定义动画」可改名挂回知识点，与旧条目合并")

print()
for i, line in enumerate(ok, 1):
    print(f"  {i}. {line}")
print(f"\n全部通过：{len(ok)}/{len(ok)}")
