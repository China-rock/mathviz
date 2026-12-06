"""新手引导（聚光灯 + 分步气泡）的行为校验。

覆盖：首次自动出现、五步走完并记住完成、帮助菜单重看、
生成成功后单次高亮渲染按钮、窗口缩放时光斑跟随。
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)

# 引导的完成标记写在 QSettings("MathViz","MathViz")。注意 PySide6 下这个
# 两参数构造固定走注册表，setDefaultFormat 对它无效，所以改用"备份—恢复"：
# 跑测试前清掉这三个键，退出时（哪怕断言失败）把原值一字不差地放回去。
import atexit
from PySide6.QtCore import QSettings

st = QSettings("MathViz", "MathViz")
_GUIDE_KEYS = ("guide.onboarding.done", "guide.hint.render.done",
               "guide.hint.extract.done")
_old_values = {k: st.value(k, None) for k in _GUIDE_KEYS}


def _restore_settings():
    # 退出清理阶段旧 QSettings 对象可能已被 Qt 回收，这里重新构造一个
    s = QSettings("MathViz", "MathViz")
    for k, v in _old_values.items():
        if v is None:
            s.remove(k)
        else:
            s.setValue(k, v)
    s.sync()


atexit.register(_restore_settings)
for k in _GUIDE_KEYS:
    st.remove(k)
st.sync()

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

from app.ui.guide import _MASK_COLOR
from app.ui.main_window import MainWindow

app = QApplication([])
w = MainWindow()
w.show()
app.processEvents()
ok = []
g = w._guide

# ---------- 0) 引导没启动时不能留下空蓝框 ----------
# _Spotlight / _Bubble 是主窗口的子控件：不显式 hide 就会随父窗口一起显示，
# 左上角出现一个 100x30 的无字蓝框（用户实测截图就是这个）。
assert not g.active, "测试开头引导就不该在跑"
assert not g._mask.isVisible() and not g._bubble.isVisible(), \
    "引导未启动时，遮罩与气泡必须藏起来"
ok.append("引导未启动时没有残留空蓝框")

# ---------- 1) 入口：帮助菜单 + 两个主按钮的体量 ----------
assert hasattr(w, "act_guide"), "帮助菜单要有「新手引导」入口"
help_menu = next((a.menu() for a in w.menuBar().actions()
                  if "帮助" in a.text()), None)
assert help_menu is not None and w.act_guide in help_menu.actions(), \
    "入口要真的挂在帮助菜单里，而不是只建了个 action"
assert w.btn_generate.minimumHeight() >= 34 and w.btn_render.minimumHeight() >= 34, \
    "生成脚本 / 渲染两个主按钮要有可点击的高度"
ok.append("帮助菜单有重看入口，两个主按钮加大了最小高度")

# ---------- 2) 首次引导：五步、聚光灯定位正确 ----------
assert st.value("guide.onboarding.done", False, type=bool) is False
assert w._maybe_show_onboarding() is True, "第一次打开应该自动走引导"
assert g.active and g.step_count == 5 and g.step_index == 0
assert g._mask.isVisible() and g._bubble.isVisible(), "启动引导后两层要显示"
assert g.target is w.drop_zone, "第一步应指投放区"
# 洞内发黑的根因：CompositionMode_Clear 清的是本控件像素，Windows 上合成出黑块；
# WA_TranslucentBackground 又给它建了独立 backing store，两者都不能再用。
import inspect
from app.ui import guide as guide_mod
_guide_src = inspect.getsource(guide_mod)
assert "p.setCompositionMode" not in _guide_src, "不能用 Clear 合成模式挖洞"
assert "setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground" not in _guide_src, \
    "遮罩不能建独立半透明 backing store"
assert not g._mask._hole.isEmpty(), "光斑要落在目标上"
# 遮罩/气泡是主窗口的子控件，几何是相对坐标；只覆盖本窗口，不抢系统置顶
assert g._mask.geometry() == QRect(0, 0, w.width(), w.height()), \
    "遮罩要铺满主窗口，但用相对坐标"
assert g._mask.windowFlags() & Qt.WindowType.WindowStaysOnTopHint == 0, \
    "遮罩不能置顶，否则会压住文件管理器"
assert 0 < _MASK_COLOR.alpha() < 255, "遮罩必须真半透明（Qt 不认 CSS rgba 字符串）"
# QLabel 也是 QFrame 子类：裸 QFrame 规则会让气泡内部每个标签都长出一个蓝框
bqss = g._bubble.styleSheet()
assert "QFrame#guideBubble" in bqss and "QFrame {" not in bqss, \
    "气泡样式必须按 objectName 精确匹配，不能让内部标签继承边框"
gb = g._bubble.geometry().translated(w.geometry().topLeft())
assert (gb.left() >= w.geometry().left() and gb.right() <= w.geometry().right()
        and gb.top() >= w.geometry().top() and gb.bottom() <= w.geometry().bottom()), \
    f"气泡不能飘到窗口外：{gb} vs {w.geometry()}"
ok.append("首次引导五步，遮罩/光斑/气泡都对准目标且不置顶")

# 窗口缩放后光斑跟着挪，不会留在旧位置
w.resize(1180, 780)
app.processEvents()
assert g._mask.geometry() == QRect(0, 0, w.width(), w.height()), \
    "缩放后遮罩没跟着窗口走"
ok.append("窗口缩放后聚光灯跟随")

# ---------- 3) 点完五步：写完成标记，不再自动弹 ----------
for _ in range(5):
    g._bubble.btn_next.click()
    app.processEvents()
assert not g.active, "走完最后一步应关闭引导"
assert not g._mask.isVisible() and not g._bubble.isVisible(), \
    "引导结束后两层必须藏起来，别再留空框"
assert st.value("guide.onboarding.done", False, type=bool) is True
assert w._maybe_show_onboarding() is False, "完成过就不该再自动弹"
ok.append("五步走完写完成标记，不再骚扰")

# ---------- 4) 帮助菜单可强制重看 ----------
w.act_guide.trigger()
app.processEvents()
assert g.active and g.step_index == 0 and g.target is w.drop_zone
g.close()          # 测试里直接关掉，不写完成标记
ok.append("帮助菜单能忽略完成标记重看")

# ---------- 5) 生成成功后单次高亮渲染按钮 ----------
assert w._hint_after_generate() is True, "第一次应提示渲染按钮"
assert g.active and g.step_count == 1 and g.target is w.btn_render
assert "脚本" in g._bubble.lbl_title.text() and "渲染" in g._bubble.lbl_text.text()
g._bubble.btn_next.click()
app.processEvents()
assert st.value("guide.hint.render.done", False, type=bool) is True
assert w._hint_after_generate() is False, "同一提示不该出现第二次"
ok.append("生成成功后高亮渲染按钮，且只提示一次")

# ---------- 6) 正在走完整引导时，单次提示不插队 ----------
w.act_guide.trigger()   # 强制重开引导
app.processEvents()
assert g.active and g.step_count == 5
assert w._hint_after_extract() is False, "引导进行中不能把人拽去单步提示"
g.close()
ok.append("完整引导进行中，节点提示不插队")

# ---------- 7) 像素：洞内保持底下控件原色，洞外真半透明 ----------
from PySide6.QtWidgets import QPushButton, QWidget
from app.ui.guide import _Spotlight

host = QWidget()
host.setStyleSheet("background:#ffffff;")
host.resize(400, 300)
target = QPushButton("TARGET", host)
target.setGeometry(20, 20, 120, 40)
target.setStyleSheet("background:#ff0000;")
host.show()
app.processEvents()
before = host.grab().toImage()
mask = _Spotlight(host)
mask.setGeometry(0, 0, 400, 300)
mask.set_target(QRect(20, 20, 120, 40))
mask.show()
target.raise_()
app.processEvents()
after = host.grab().toImage()
assert after.pixelColor(250, 200).name() != "#ffffff", "洞外要压暗一层"
assert after.pixelColor(60, 40) == before.pixelColor(60, 40), \
    "洞内必须原样露出底下控件，不能被清成黑色"
ok.append("像素验证：洞内原色、洞外半透明")

print("PASS " + " | ".join(ok))
