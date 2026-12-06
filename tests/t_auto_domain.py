"""「全能（自动检测）」档的行为校验。

覆盖：跨学科提取提示词、逐条学科标注的解析、活动学科分流（双击/整合/
会话切换）、左栏标签、批量按条分流、缓存按检测学科归档。

注意 QSettings("MathViz","MathViz") 在 PySide6 下固定走注册表，测试会
备份全部键、退出时原样恢复，避免污染用户设置。
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)

import atexit
from PySide6.QtCore import QSettings

st = QSettings("MathViz", "MathViz")
_old_values = {k: st.value(k) for k in st.allKeys()}


def _restore_settings():
    s = QSettings("MathViz", "MathViz")
    for k in s.allKeys():
        s.remove(k)
    for k, v in _old_values.items():
        s.setValue(k, v)
    s.sync()


atexit.register(_restore_settings)
for k in st.allKeys():
    st.remove(k)
st.sync()

from PySide6.QtWidgets import QApplication, QListWidgetItem

from app.core import cache, config, domains, llm, prompt
from app.ui import main_window as mw

app = QApplication.instance() or QApplication([])
ok = []


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)
    ok.append(msg)


# ---------- 1) 领域包与提示词 ----------

check("auto" == domains.AUTO_DOMAIN, "auto 通道 key 稳定")
check("auto" in [p.key for p in domains.list_packs()], "下拉里出现全能档")
check("other" not in [p.key for p in domains.list_packs()],
      "other 只作检测结果，不出现在下拉")
check('"domain"' in prompt.EXTRACT_SYSTEM_AUTO
      and "math/physics/linalg/prob/dsa/other" in prompt.EXTRACT_SYSTEM_AUTO,
      "全能提取提示词要求逐条标注学科候选")
check("跨学科" in prompt.EXTRACT_SYSTEM_AUTO
      and "不同学科" in prompt.EXTRACT_SYSTEM_AUTO,
      "全能提取提示词明确允许跨学科混提")
check("物理" in prompt.TECH_AUTO and "数据结构" in prompt.TECH_AUTO
      and "其他学科" in prompt.TECH_AUTO,
      "通用技法覆盖五个内置学科与 other")

# ---------- 2) 学科归一化 ----------

cases = {"math": "math", "物理": "physics", "线性代数": "linalg",
         "PROB": "prob", "Other": "other", "auto": None, "化学": None, "": None}
for raw, expected in cases.items():
    check(domains.normalize_key(raw) == expected,
          f"学科归一化 {raw!r} -> {expected!r}")
check(domains.label_for("other") == "其他学科"
      and domains.label_for("???") == "未识别学科",
      "学科标签含 other 与未知兜底")

# ---------- 3) 解析层保留 domain ----------

raw = ('[{"title":"自由落体","description":"匀加速","level":"高中","domain":"physics"},'
       '{"title":"正态分布","description":"钟形曲线","level":"大学基础","domain":"prob"},'
       '{"title":"燃烧反应","description":"分子碰撞","level":"高中","domain":"化学"}]')
plain = llm._parse_json_array(raw)
check(all("domain" not in p for p in plain), "普通档解析不带 domain 字段")
auto = llm._parse_json_array(raw, subject="跨学科", with_domain=True)
check([p["domain"] for p in auto] == ["physics", "prob", "other"],
      "全能档保留合法学科、未知学科归到 other")
check(all(p["title"] for p in auto), "全能档仍保留原有 title/description/level")

# ---------- 4) extract_points 的全能分支 ----------

_real_chat = llm.chat
calls = []


def fake_chat(system, user, **kwargs):
    calls.append(system)
    return raw


llm.chat = fake_chat
try:
    pts = llm.extract_points("课件文本", "auto")
finally:
    llm.chat = _real_chat
check(calls and calls[0] is prompt.EXTRACT_SYSTEM_AUTO,
      "全能档提取确实使用跨学科提取提示词")
check([p.get("domain") for p in pts] == ["physics", "prob", "other"],
      "extract_points 把学科一路带到结果里")

# ---------- 5) UI：下拉、分流、标签、双击、整合、会话切换 ----------

w = mw.MainWindow()
check(domains.UI_DEFAULT_DOMAIN == "auto"
      and w.combo_domain.currentData() == "auto",
      "新用户打开软件时学科默认选中全能档")
check(w._auto_domain == "math",
      "全能档未检测到具体知识点前，内部兜底仍是数学")
KPS = [
    {"title": "自由落体", "description": "匀加速", "level": "高中", "domain": "physics"},
    {"title": "正态分布", "description": "钟形曲线", "level": "大学基础", "domain": "prob"},
    {"title": "燃烧反应", "description": "分子碰撞", "level": "高中", "domain": "other"},
    {"title": "动量守恒", "description": "碰撞前后", "level": "高中", "domain": "physics"},
]
w.knowledge_points = list(KPS)
w.point_list.clear()
for k in KPS:
    QListWidgetItem(w._kp_label(k), w.point_list)

idx_auto = w.combo_domain.findData("auto")
check(idx_auto >= 0, "下拉能选到全能档")
w.combo_domain.setCurrentIndex(idx_auto)
check("物理" in w.point_list.item(0).text()
      and "概率统计" in w.point_list.item(1).text()
      and "其他学科" in w.point_list.item(2).text(),
      "全能档左栏每条都挂自己的学科标签")
check(w._current_domain() == "math" and w._kp_domain(KPS[0]) == "physics",
      "未双击时活动学科为默认，但每条的知识点学科独立可读")

# 双击：把该条的学科定为活动学科
_real_ensure = w._ensure_chat_topic
_real_send = w._send_message
_real_get = cache.get
_sent = []
w._ensure_chat_topic = lambda *a, **k: None
w._send_message = lambda text, **k: _sent.append(text)
cache.get = lambda *a, **k: None
try:
    w.point_list.setCurrentRow(1)
    w.on_point_activated(None)
    check(w._auto_domain == "prob" and w._current_domain() == "prob",
          "双击知识点后活动学科按检测结果切换")
    check(_sent and "正态分布" in _sent[-1], "双击照常送入对话")

    # 整合：取占多数的学科（physics 2 票 vs prob 1 票）
    for i in (0, 1, 3):
        w.point_list.item(i).setSelected(True)
    w._send_message = lambda text, **k: _sent.append(text)
    w.on_merge_points()
    check(w._auto_domain == "physics",
          "跨学科整合取占多数的学科定技法")
    check("学科：物理" in _sent[-1] and "学科：概率统计" in _sent[-1],
          "整合消息给每条知识点带上学科，便于 AI 判断")
finally:
    w._ensure_chat_topic = _real_ensure
    w._send_message = _real_send
    cache.get = _real_get

# 会话切换：学科随会话存档/恢复，切回旧对话不串台
w._auto_domain = "dsa"
w.chat_bubbles = [("user", "测试")]
archived = w._archive_current_chat()
session = w.chat_sessions[-1] if w.chat_sessions else None
check(archived and session and session["domain"] == "dsa",
      "会话归档时记下当时学科")
w._auto_domain = "math"
w._load_chat_session(session)
check(w._auto_domain == "dsa", "切回旧会话恢复它自己的学科")
w._start_new_chat()
check(w._auto_domain == "math", "开新对话时活动学科归位")

# 切回普通档：学科标签消失，分流不再生效
w.combo_domain.setCurrentIndex(w.combo_domain.findData("math"))
check(w._current_domain() == "math" and w._kp_domain(KPS[0]) == "math",
      "切回普通档后按用户选的学科走")
check("物理" not in w.point_list.item(0).text(),
      "切回普通档后学科标签撤掉")

# ---------- 6) 批量按条分流 ----------

seen_domains = []


def fake_generate(title, desc, level, context, scene_name, domain="math", plan=""):
    seen_domains.append(domain)
    return "from manim import *\nclass Demo(Scene):\n    def construct(self):\n        self.wait()"


_real_generate = llm.generate_script
_real_force = llm.force_scene_name
_real_check = mw.validator.check
_real_hints = mw.validator.layout_hints
_real_pacing = mw.validator.pacing_report
_real_render = mw.renderer.render
_real_probe = mw.renderer.probe_video
llm.generate_script = fake_generate
llm.force_scene_name = lambda code, name: code
mw.validator.check = lambda code, name: (True, "")
mw.validator.layout_hints = lambda code: []
mw.validator.pacing_report = lambda code: (0, "")
mw.renderer.render = lambda *a, **k: (True, "/tmp/fake.mp4", "")
mw.renderer.probe_video = lambda *a, **k: None
try:
    worker = mw.BatchWorker(KPS[:3], "low", "auto")
    worker._run()
finally:
    llm.generate_script = _real_generate
    llm.force_scene_name = _real_force
    mw.validator.check = _real_check
    mw.validator.layout_hints = _real_hints
    mw.validator.pacing_report = _real_pacing
    mw.renderer.render = _real_render
    mw.renderer.probe_video = _real_probe

check(seen_domains == ["physics", "prob", "other"],
      f"批量队列逐条按检测学科生成：{seen_domains}")

# ---------- 7) 缓存按检测学科归档 ----------

w.combo_domain.setCurrentIndex(idx_auto)
saved = []
_real_save = cache.save
_real_record = cache.record_video
cache.save = lambda domain, *a, **k: saved.append(domain)
cache.record_video = lambda domain, *a, **k: None
try:
    w._on_batch_item("燃烧反应", "code", "", "")
finally:
    cache.save = _real_save
    cache.record_video = _real_record
check(saved == ["other"],
      f"批量成果按该条自己的学科归档：{saved}")

print("PASS " + " | ".join(ok))
