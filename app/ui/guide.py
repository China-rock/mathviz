"""新手引导：把「下一步该点哪儿」用聚光灯直接指出来。

为什么要做这一层：主窗口有左（课件/知识点）、中（对话）、右（脚本/渲染）三栏，
「生成脚本」和「渲染」分处底部与右上角。对第一次打开的人，按钮本身再清楚，
他也未必知道这三栏是一条流水线。 tooltip 要先把鼠标悬上去才出现，等于让
迷路的人自己找路标 —— 所以这里主动打光。

设计要点：
  * 遮罩层鼠标全穿透：用户能直接点被高亮的按钮，引导不拦路；
  * 高亮框挖成透明洞：目标按钮保持原样，视觉上"从暗处浮出来"；
  * 每一步都说明"为什么点这里"，点完可继续下一步，也能随时跳过；
  * 完成状态记在 QSettings，只在第一次自动出现；帮助菜单可随时重看。

单步提示 `Guide.hint()` 用于"做完一件事之后的下一步"：生成脚本成功就指渲染，
提取知识点完成就指列表。两者各只提示一次，不唠叨。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout, QWidget)

_ACCENT = "#4a9eff"
# Qt 的 QColor 不认 CSS 那套 rgba(...) 字符串 —— 传进去会得到无效色，
# fillRect 出来就是死黑一片。必须用四个整数参数构造，才是真的半透明。
_MASK_COLOR = QColor(12, 16, 24, 105)
_BUBBLE_W = 390


def _settings() -> QSettings:
    return QSettings("MathViz", "MathViz")


class _Spotlight(QWidget):
    """半透明遮罩，目标矩形处挖洞并描一圈高亮边。鼠标事件全部穿透。

    它是主窗口的**子控件**，不是置顶顶层窗：只盖住 MathViz 自己，
    用户为选课件弹出的文件管理器 / 系统对话框不会被压在黑底下。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        # 不要用 WA_TranslucentBackground：那会给自己建一层独立 backing store，
        # 洞内清成透明后 Windows 合成时露出的是黑色，而不是父窗口里的按钮。
        # 普通子控件直接在父窗口上画，没画到的地方自然就是原来的控件。
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._hole = QRect()

    def set_target(self, rect: QRect):
        self._hole = rect
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        if self._hole.isEmpty():
            p.fillRect(r, _MASK_COLOR)
            return
        # 四块半透明矩形拼出"洞"：洞内一笔不画，下面的控件原样透出来。
        # 早期用 CompositionMode_Clear 挖洞，离屏 grab 看着正常，真实屏幕上
        # 却把投放区清成一片黑 —— Clear 清的是本控件的像素，不是父窗口的。
        h = self._hole.intersected(r)
        p.fillRect(QRect(0, 0, r.width(), h.top()), _MASK_COLOR)
        p.fillRect(QRect(0, h.bottom() + 1, r.width(),
                         r.height() - h.bottom() - 1), _MASK_COLOR)
        p.fillRect(QRect(0, h.top(), h.left(), h.height()), _MASK_COLOR)
        p.fillRect(QRect(h.right() + 1, h.top(),
                         r.width() - h.right() - 1, h.height()), _MASK_COLOR)
        edge = self._hole.adjusted(-4, -4, 4, 4)
        p.setPen(QPen(QColor(_ACCENT), 3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(edge, 9, 9)


class _Bubble(QFrame):
    """引导气泡：第几步 / 标题 / 为什么 / 下一步。"""

    next_clicked = Signal()
    skip_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # 同样是主窗口的子控件：不抢系统窗口的置顶权，也不挡文件管理器
        # 注意：QLabel 继承 QFrame！裸 QFrame 选择器会把气泡内部每个标签
        # 都画上蓝框，所以只按 objectName 精确匹配气泡这一层。
        self.setObjectName("guideBubble")
        self.setStyleSheet(
            ("QFrame#guideBubble { background:#ffffff; border:2px solid %s; border-radius:10px; }" % _ACCENT)
            + " QLabel { color:#23272e; background:transparent; border:none; }"
            + (" QPushButton { background:%s; color:#ffffff; border:none;"
               " border-radius:5px; padding:6px 14px; }" % _ACCENT))

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(6)

        self.lbl_step = QLabel("")
        f = QFont("Microsoft YaHei", 9)
        self.lbl_step.setFont(f)
        self.lbl_step.setStyleSheet("color:#6b7280;")
        v.addWidget(self.lbl_step)

        self.lbl_title = QLabel("")
        f = QFont("Microsoft YaHei", 13)
        f.setBold(True)
        self.lbl_title.setFont(f)
        v.addWidget(self.lbl_title)

        self.lbl_text = QLabel("")
        self.lbl_text.setWordWrap(True)
        f = QFont("Microsoft YaHei", 10)
        self.lbl_text.setFont(f)
        v.addWidget(self.lbl_text)

        row = QHBoxLayout()
        self.btn_skip = QPushButton("跳过")
        self.btn_skip.setStyleSheet(
            "QPushButton { background:#f1f2f4; color:#5b6270; border:none; "
            "border-radius:5px; padding:6px 12px; }")
        self.btn_skip.clicked.connect(self.skip_clicked.emit)
        self.btn_next = QPushButton("下一步 ›")
        self.btn_next.setDefault(True)
        self.btn_next.clicked.connect(self.next_clicked.emit)
        row.addWidget(self.btn_skip)
        row.addStretch(1)
        row.addWidget(self.btn_next)
        v.addLayout(row)

    def set_step(self, index: int, total: int, title: str, text: str,
                 next_label: str = ""):
        self.lbl_step.setText(f"新手引导 · {index} / {total}")
        self.lbl_title.setText(title)
        self.lbl_text.setText(text)
        self.btn_next.setText(next_label or ("下一步 ›" if index < total else "完成 ✓"))
        self.adjustSize()


class Guide(QObject):
    """管理一次引导流程；目标用 getter 延迟取，避免界面还没建好时就抓空。"""

    def __init__(self, window: QWidget):
        super().__init__()
        self.window = window
        self._mask = _Spotlight(window)
        self._bubble = _Bubble(window)
        # 子控件默认会跟着父窗口一起显示！不显式 hide 的话，即使引导已完成，
        # 左上角也会留一个 100x30 的空蓝框（_Bubble 没 set_step 时字全是空的）。
        self._mask.hide()
        self._bubble.hide()
        self._bubble.next_clicked.connect(self.next)
        self._bubble.skip_clicked.connect(self.close)
        self._steps: list[tuple] = []
        self._index = 0
        self._key = ""
        self._target: QWidget | None = None
        self._active = False
        window.installEventFilter(self)

    @property
    def active(self) -> bool:
        return self._active

    @property
    def step_index(self) -> int:
        return self._index

    @property
    def step_count(self) -> int:
        return len(self._steps)

    @property
    def target(self) -> QWidget | None:
        return self._target

    def eventFilter(self, obj, event):
        # 引导期间用户挪了窗口，遮罩和气泡跟着走，不然光就打歪了
        if obj is self.window and self._active and event.type() in (
                QEvent.Type.Move, QEvent.Type.Resize):
            self._place()
        return False

    def start(self, steps: list[tuple], key: str = "guide.onboarding.done",
              force: bool = False) -> bool:
        """启动多步引导。steps 每项为 (widget_getter, title, text, next_label)。"""
        if self._active:
            self.close()
        if not force and _settings().value(key, False, type=bool):
            return False
        self._steps = list(steps)
        self._key = key
        self._index = 0
        if not self._steps:
            return False
        self._active = True
        self._show()
        return True

    def hint(self, widget_getter, title: str, text: str, key: str,
             next_label: str = "知道了") -> bool:
        """操作完成后的单次提示；同一 key 只烦用户一次。"""
        if self._active:
            return False      # 正在走完整引导，别把人半路拽出来
        return self.start(
            [(widget_getter, title, text, next_label)], key=key)

    def next(self):
        self._index += 1
        if self._index >= len(self._steps):
            self.close(done=True)
        else:
            self._show()

    def close(self, done: bool = False):
        if done and self._key:
            _settings().setValue(self._key, True)
            _settings().sync()
        self._mask.hide()
        self._bubble.hide()
        self._target = None
        self._active = False

    def _show(self):
        getter, title, text, label = self._steps[self._index]
        w = getter()
        if w is None:
            # 目标控件被布局换掉了就跳过去，别让引导卡死在空指针上
            self.next()
            return
        self._target = w
        self._bubble.set_step(self._index + 1, len(self._steps),
                              title, text, label)
        self._place()
        self._mask.show()
        self._bubble.show()
        self._bubble.raise_()

    def _place(self):
        if self._target is None:
            return
        win = self.window.geometry()
        # 遮罩和气泡都是主窗口的子控件，几何必须用相对坐标。
        # 全局坐标只用来算目标在哪，最后再减回窗口左上角。
        self._mask.setGeometry(0, 0, win.width(), win.height())
        top_left = self._target.mapToGlobal(QPoint(0, 0))
        target = QRect(top_left, self._target.size())
        self._mask.set_target(target.translated(-win.topLeft()))

        bw = max(_BUBBLE_W, self._bubble.sizeHint().width())
        bh = self._bubble.sizeHint().height()
        bx = target.center().x() - bw // 2
        bx = max(win.left() + 8, min(bx, win.right() - bw - 8))
        by = target.bottom() + 16
        if by + bh > win.bottom() - 8:
            by = target.top() - bh - 16
        by = max(win.top() + 8, min(by, win.bottom() - bh - 8))
        self._bubble.setGeometry(QRect(bx - win.left(), by - win.top(), bw, bh))
