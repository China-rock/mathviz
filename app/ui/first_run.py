"""首次启动向导：配模型 Key、装 LaTeX。

开发环境下这两件事都不是问题（Key 在 .env 里、LaTeX 早就装好了），所以以前
没有界面。但打包分发后目标机器上一无所有，没有界面就等于软件不可用 ——
用户既不知道去哪申请 Key，也不知道为什么渲染必然失败。

多供应商之后，这个对话框还要承担"选哪家"：Key 的形态各家不同（DeepSeek 是
`sk-` + 48 位，智谱是 `id.secret`，Google 是 `AIza`），写死一套校验只会把
正常 Key 拦在门外。所以校验规则来自 providers.Provider 档案。
"""
import re

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProxyStyle, QPushButton,
                               QStyle, QVBoxLayout)

from app.core import config, providers, texenv


class _DotPasswordStyle(QProxyStyle):
    """把密码字符固定成实心圆点 ●。

    PySide6 没有暴露 QLineEdit::passwordCharacter，遮蔽字符只能由 QStyle 的
    SH_LineEdit_PasswordCharacter 决定：Windows 11 风格给的是 ●，但别的风格
    （Fusion 之类）会用 *，换台机器就可能显示成星号。这里统一压成 ●，
    保证任何机器上都是"输密码"的手感。
    """

    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_LineEdit_PasswordCharacter:
            return 0x25CF          # ●
        return super().styleHint(hint, option, widget, returnData)


class ApiKeyDialog(QDialog):
    """选供应商 + 填该家的 Key。

    保存位置是用户目录的 .env（打包后程序目录可能只读），不入库、不进安装包。
    各家 Key 分变量名存放，换一家不会把上一家的抹掉。
    """

    def __init__(self, parent=None, first_run: bool = False,
                 provider_id: str | None = None):
        super().__init__(parent)
        self.first_run = first_run
        self._pid = providers.get(provider_id or config.current_provider_id()).id
        self.setWindowTitle("配置模型 API Key" if first_run else "更换模型 / 修改 Key")
        self.setMinimumWidth(540)

        v = QVBoxLayout(self)
        v.setSpacing(10)

        # ---- 供应商下拉
        row_p = QHBoxLayout()
        row_p.addWidget(QLabel("模型供应商："))
        self.combo_provider = QComboBox()
        for pid in providers.ids():
            p = providers.PROVIDERS[pid]
            self.combo_provider.addItem(p.label, pid)
        row_p.addWidget(self.combo_provider, 1)
        v.addLayout(row_p)

        self.lbl_note = QLabel("")
        self.lbl_note.setWordWrap(True)
        self.lbl_note.setEnabled(False)       # 借系统灰，深浅主题都看得清
        v.addWidget(self.lbl_note)

        # ---- 端点 / 模型（自定义档要手填，其它档允许覆盖）
        row_b = QHBoxLayout()
        row_b.addWidget(QLabel("端点："))
        self.ed_base = QLineEdit()
        self.ed_base.setPlaceholderText("https://…/v1")
        self.ed_base.setClearButtonEnabled(True)
        row_b.addWidget(self.ed_base, 1)
        v.addLayout(row_b)

        row_m = QHBoxLayout()
        row_m.addWidget(QLabel("模型："))
        self.ed_model = QLineEdit()
        self.ed_model.setPlaceholderText("deepseek-flash")
        self.ed_model.setClearButtonEnabled(True)
        row_m.addWidget(self.ed_model, 1)
        v.addLayout(row_m)

        # ---- Key
        lead = QLabel(
            "MathViz 调用大模型把课件变成 Manim 脚本，需要你自己的 Key。\n"
            f"Key 只保存在本机：{config.ENV_FILE}\n"
            "不会随安装包发给别人，也不会上传到供应商之外的任何地方。")
        lead.setWordWrap(True)
        v.addWidget(lead)

        row = QHBoxLayout()
        self.ed_key = QLineEdit()
        self.ed_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_key.setStyle(_DotPasswordStyle())     # 遮蔽字符固定为 ●
        self.ed_key.setClearButtonEnabled(True)
        row.addWidget(self.ed_key, 1)
        self.btn_show = QPushButton("显示")
        self.btn_show.setCheckable(True)
        self.btn_show.setFixedWidth(56)
        self.btn_show.setToolTip("按住核对刚粘贴的内容，看完记得点回「隐藏」")
        self.btn_show.toggled.connect(self._on_toggle_show)
        row.addWidget(self.btn_show)
        v.addLayout(row)

        # 圆点遮住之后看不出"到底粘上没有"，所以报个位数
        self.lbl_count = QLabel("")
        self.lbl_count.setEnabled(False)
        v.addWidget(self.lbl_count)

        # 信号放在最后连：预填已有 Key 会触发 textChanged，而 _sync_key 要用
        # btn_show / lbl_count，连早了会在控件还没建好时炸掉
        self.ed_key.textChanged.connect(self._sync_key)

        self.lbl_apply = QLabel("")
        self.lbl_apply.setWordWrap(True)
        v.addWidget(self.lbl_apply)

        row_btn = QHBoxLayout()
        self.btn_apply = QPushButton("去官网申请 Key")
        self.btn_apply.clicked.connect(self._open_key_url)
        row_btn.addWidget(self.btn_apply)
        row_btn.addStretch(1)
        self.btn_ok = QPushButton("保存" if first_run else "保存并关闭")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self._on_ok)
        row_btn.addWidget(self.btn_ok)
        if not first_run:      # 首次启动时不能跳过，否则后面每一步都会失败
            btn_cancel = QPushButton("取消")
            btn_cancel.clicked.connect(self.reject)
            row_btn.addWidget(btn_cancel)
        v.addLayout(row_btn)

        self.combo_provider.currentIndexChanged.connect(self._on_provider_changed)
        self.combo_provider.setCurrentIndex(
            max(0, self.combo_provider.findData(self._pid)))
        self._load_provider(self._pid)
        self._sync_key()

    # ---------- 供应商

    @property
    def provider(self) -> providers.Provider:
        return providers.get(self.combo_provider.currentData() or self._pid)

    def _load_provider(self, pid: str):
        """把档案里的端点/模型/提示灌进控件；Key 预填该家已存的那一把。"""
        p = providers.get(pid)
        self._pid = p.id
        # 各家端点/模型分开存；读取统一走 config，界面不自己解释 llm.json
        base = config.provider_override(p.id, "base_url") or p.base_url
        model = config.provider_override(p.id, "model") or p.model
        self.ed_base.setText(base)
        self.ed_model.setText(model)
        self.ed_base.setPlaceholderText(
            "必填：https://…/v1" if p.id == "custom" else "留空则用默认端点")
        self.ed_model.setPlaceholderText(
            "必填：模型名" if p.id == "custom" else "留空则用默认模型")

        hint = f"（Key {p.key_hint}）" if p.key_hint else ""
        if p.requires_key:
            self.ed_key.setPlaceholderText(f"粘贴你的 Key {hint}".strip())
        else:
            self.ed_key.setPlaceholderText("这家不需要 Key，可留空")
        # 本地模型不需要 Key，却显示"去申请 Key"是自相矛盾的
        self.btn_apply.setVisible(bool(p.key_url) and p.requires_key)
        self.btn_apply.setText(f"去 {p.label} 申请 Key")
        self.lbl_note.setText(p.note)
        existing = config.get_api_key(p.id)
        if existing:
            self.ed_key.setText(existing)
        else:
            self.ed_key.clear()
        self._sync_key()

    def _on_provider_changed(self, _idx: int):
        self._load_provider(self.provider.id)

    def _open_key_url(self):
        url = self.provider.key_url
        if url:
            QDesktopServices.openUrl(QUrl(url))

    # ---------- 输入体验

    def _on_toggle_show(self, on: bool):
        """显示 / 隐藏切换。显示时用等宽字体，长串 Key 才核对得清。"""
        self.ed_key.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        self.btn_show.setText("隐藏" if on else "显示")
        if on:
            f = self.ed_key.font()
            f.setStyleHint(QFont.StyleHint.Monospace)
            self.ed_key.setFont(f)
        else:
            f = self.ed_key.font()
            f.setStyleHint(QFont.StyleHint.System)
            self.ed_key.setFont(f)
        self._sync_key()

    def _sync_key(self):
        """去掉误粘进来的空白，并把"粘上没有"用位数反馈出来。"""
        text = self.ed_key.text()
        clean = re.sub(r"\s+", "", text)      # Key 里不该有空格/换行，多半是粘来的
        if clean != text:
            pos = self.ed_key.cursorPosition()
            # 光标按「它前面还剩多少字符」落位。直接沿用原偏移的话，被删掉的空白
            # 仍占着位置，光标就会飘到右边的错地方。
            head = len(re.sub(r"\s+", "", text[:pos]))
            self.ed_key.blockSignals(True)
            self.ed_key.setText(clean)
            self.ed_key.setCursorPosition(min(head, len(clean)))
            self.ed_key.blockSignals(False)
            text = clean
        self.key_len = len(text)
        if not text:
            self.lbl_count.setText("")
        elif self.btn_show.isChecked():
            self.lbl_count.setText(f"共 {self.key_len} 位")
        else:
            self.lbl_count.setText(
                f"已输入 {self.key_len} 位（以圆点显示，点右侧「显示」可核对）")
        self._sync_apply_label()

    def _sync_apply_label(self):
        p = self.provider
        if not p.key_url or not p.requires_key:
            self.lbl_apply.setText("")
            return
        self.lbl_apply.setText(
            f"还没有 Key？点下面的按钮去 {p.label} 官网申请：{p.key_url}")

    # ---------- 保存

    def _on_ok(self):
        p = self.provider
        key = self.ed_key.text().strip()
        base = self.ed_base.text().strip()
        model = self.ed_model.text().strip()

        if p.requires_key and not key:
            QMessageBox.warning(
                self, "Key 为空",
                f"请粘贴你的 {p.label} API Key；"
                "若想用本地模型，请把供应商改成「本地 · Ollama」。")
            return

        # 形态校验只做提示，不硬拦：各家格式会变，拦死了就是给自己挖坑
        title, warn = "", ""
        if key and p.key_hint and p.key_hint.startswith("sk-") \
                and not key.startswith("sk-"):
            title = f"看起来不像 {p.label} 的 Key"
            warn = (f"{p.label} 的 Key 通常以 sk- 开头，"
                    f"你填的是「{key[:3]}…」（共 {len(key)} 位）。")
        elif key and p.key_typical_len and len(key) < p.key_typical_len - 15:
            title = "Key 看起来不完整"
            warn = (f"{p.label} 的 Key 一般 {p.key_typical_len} 位左右，"
                    f"你这里只有 {len(key)} 位，多半是复制时没选全。")
        elif key and p.id == "zhipu" and "." not in key:
            title = "看起来不像智谱的 Key"
            warn = ("智谱的 Key 是「id.secret」两段式（中间有个点），"
                    f"你填的没有点，共 {len(key)} 位。")
        if warn:
            r = QMessageBox.question(self, title, warn + "\n仍然保存吗？")
            if r != QMessageBox.StandardButton.Yes:
                return

        if p.id == "custom" and (not base or not model):
            QMessageBox.warning(
                self, "还差端点或模型名",
                "「自定义」档要自己填 OpenAI 兼容端点（以 /v1 结尾）和模型名。")
            return
        if base and not re.match(r"^https?://", base):
            QMessageBox.warning(
                self, "端点格式不对", "端点要以 http:// 或 https:// 开头。")
            return

        # 先记供应商，再存 Key —— save_api_key 不带 provider_id 时按"当前"落盘。
        # 真正的选择只写 llm.json；QSettings 里没有、也不需要 llm_provider 这个键。
        config.save_provider(p.id, base_url=base, model=model)
        if key:
            config.save_api_key(key, provider_id=p.id)
        self.accept()


def show_tex_guide(parent=None, title: str = "需要先安装 LaTeX") -> bool:
    """没有 LaTeX 时给一份能照着做的说明。返回 True 表示用户点了「去下载」。"""
    _, detail = texenv.check()
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setText(
        "没检测到 LaTeX，公式渲染无法进行。\n"
        "⚠️ 安装 MiKTeX 时务必勾选「自动安装缺失宏包」——漏了这项，"
        "渲染会卡在看不见的弹窗上直到超时（详见下方步骤 2）。")
    box.setInformativeText(detail)
    btn_go = box.addButton("去下载 MiKTeX", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("以后再说", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(btn_go)
    box.exec()
    if box.clickedButton() is btn_go:
        QDesktopServices.openUrl(QUrl(texenv.MIKTEX_DOWNLOAD_URL))
        return True
    return False


def tex_ready(parent=None) -> bool:
    """渲染前的 LaTeX 预检：缺环境就弹引导，并把这次渲染拦下来。

    拦下来是对的 —— 不拦的话用户要等 manim 跑半天，最后只看到一句
    "latex is not recognized"，根本不知道该装什么。
    """
    ok, _ = texenv.check()
    if ok:
        return True
    show_tex_guide(parent)
    return False


def maybe_notify_tex(parent=None) -> None:
    """启动时的温柔提醒：只提示一次，别每次启动都弹。"""
    ok, _ = texenv.check()
    if ok:
        return
    st = QSettings("MathViz", "MathViz")
    if st.value("tex_notified", False, type=bool):
        return
    st.setValue("tex_notified", True)
    show_tex_guide(parent, title="提示：还差一个 LaTeX 环境")
