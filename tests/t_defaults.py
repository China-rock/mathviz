"""默认设置校验：新装用户应当是「主题追随系统 + 清空前确认」。

QSettings 两参数构造在 PySide6 下走注册表，setDefaultFormat 管不到，
所以照 t_guide.py 的做法：备份—清空—恢复，测试不碰用户真实设置。
"""
import atexit
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)

from PySide6.QtCore import QSettings

st = QSettings("MathViz", "MathViz")
_KEYS = ("ui_theme", "clear_confirm")
_old = {k: st.value(k, None) for k in _KEYS}


def _restore():
    s = QSettings("MathViz", "MathViz")
    for k, v in _old.items():
        if v is None:
            s.remove(k)
        else:
            s.setValue(k, v)
    s.sync()


atexit.register(_restore)
for k in _KEYS:
    st.remove(k)
st.sync()

from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow
from app.ui.settings_dialog import SettingsDialog

app = QApplication([])
ok = []

# ---------- 1) 设置对话框：没有历史设置时应该呈现的默认值 ----------
d = SettingsDialog()
d.load()
assert d.combo_theme.currentData() == "system", \
    f"主题默认应为「追随系统」，实际 {d.combo_theme.currentData()!r}"
assert d.chk_clear_confirm.isChecked() is True, \
    "「清空工作区前弹出确认窗口」默认应勾选"
ok.append("选项对话框默认：追随系统 + 清空前确认")

# ---------- 2) 主窗口启动时按同一套默认值生效 ----------
w = MainWindow()
assert getattr(w, "_theme_mode", None) == "system", \
    f"主窗口主题默认应为 system，实际 {getattr(w, '_theme_mode', None)!r}"
ok.append("主窗口启动时按追随系统生效")

# ---------- 3) 其余读取主题的入口也要同步（别让反馈窗留在浅色） ----------
for rel in ("app/main.py", "app/ui/feedback_dialog.py", "app/ui/feedback_inbox.py",
            "app/ui/main_window.py", "app/ui/settings_dialog.py"):
    text = (Path(ROOT) / rel).read_text(encoding="utf-8")
    assert '"ui_theme", "system", type=str' in text, \
        f"{rel} 的 ui_theme 默认值还没改成 system"
ok.append("五处主题读取入口统一默认 system")

print("PASS " + " | ".join(ok))
