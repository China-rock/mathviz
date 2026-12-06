"""多模型改造的回归面：脱敏、对话框联动、设置页标签。

只覆盖 "换了供应商之后容易悄悄坏掉" 的那几处，协议层由 t_providers.py 负责。
"""
import os
import sys
import tempfile

PROJ = str(__import__("pathlib").Path(__file__).resolve().parents[1])
sys.path.insert(0, PROJ)

TMP = tempfile.mkdtemp(prefix="multimodel_")
os.environ["MATHVIZ_USER_DIR"] = TMP
for _k in ("MATHVIZ_PROVIDER", "MATHVIZ_BASE_URL", "MATHVIZ_MODEL",
           "MATHVIZ_CODE_MAX_TOKENS", "MATHVIZ_API_KEY_ENV_NAME",
           "DEEPSEEK_API_KEY_ENV_NAME", "DEEPSEEK_API_KEY",
           "DEEPSEEK_APIKEY", "DEEPSEEK_KEY", "MOONSHOT_API_KEY",
           "DASHSCOPE_API_KEY", "ZHIPU_API_KEY", "OPENROUTER_API_KEY",
           "SILICONFLOW_API_KEY", "OLLAMA_API_KEY"):
    os.environ.pop(_k, None)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

app = QApplication([])

from app.core import config, feedback, providers  # noqa: E402
from app.ui.first_run import ApiKeyDialog  # noqa: E402
from app.ui.settings_dialog import SettingsDialog  # noqa: E402

config.ENV_FILE_FALLBACK = config.DATA_DIR / "none.env"

ok, bad = [], []
_n = [0]


def check(cond, msg):
    """msg 只在失败时有用（描述哪里不对），通过就只计数。"""
    _n[0] += 1
    if not cond:
        bad.append(msg)
        print("  ✗", msg)


def reset():
    for _k in ("MATHVIZ_PROVIDER", "MATHVIZ_BASE_URL", "MATHVIZ_MODEL",
               "MATHVIZ_CODE_MAX_TOKENS", "MATHVIZ_API_KEY_ENV_NAME"):
        os.environ.pop(_k, None)
    for f in (config.ENV_FILE, config.PROVIDER_FILE):
        if f.exists():
            f.unlink()


# ---------- 1) 反馈码脱敏：别家的 Key 也不能漏 ----------
reset()
LEAKS = [
    ("sk-or-v1-0123456789abcdef0123456789abcdef", "OpenRouter"),
    ("AIzaSyD-0123456789abcdefghijklmnopq", "Google"),
    ("0123456789abcdef0123456789abcdef.SECRET0123456789", "智谱 id.secret"),
    ("Bearer " + "a1b2" * 10, "Bearer 裸串"),
    ("sk-" + "x" * 40, "DeepSeek 形态"),
]
for raw, label in LEAKS:
    for probe in (raw, raw.replace("Bearer ", "")):
        out = feedback.redact(f"call failed: {probe} end")
        check(probe not in out, f"{label} 的 Key 漏进了反馈码：{out}")
ok.append(f"{len(LEAKS)} 种 Key 形态都被抹掉")

# 不能把日志里该留的东西抹掉
keep = [
    "manim version 0.22.0",
    "deepseek-flash / moonshot-v1-32k",
    "MiKTeX dvisvgm exit 87",
]
for s in keep:
    check(feedback.redact(s) == s, f"误伤了正常日志：{s} -> {feedback.redact(s)}")
ok.append("版本号、模型名、错误摘要保持原样")

# ---------- 2) Key 对话框：切供应商时端点/模型/Key 跟着换 ----------
reset()
d = ApiKeyDialog(None, first_run=True)
check(d.combo_provider.count() == len(providers.PROVIDERS),
      f"下拉项数不对：{d.combo_provider.count()}")
check(d.combo_provider.currentData() == "deepseek", d.combo_provider.currentData())
check(d.ed_base.text() == "https://api.deepseek.com", d.ed_base.text())
check(d.ed_model.text() == "deepseek-flash", d.ed_model.text())

i = d.combo_provider.findData("zhipu")
d.combo_provider.setCurrentIndex(i)
check(d.provider.id == "zhipu", d.provider.id)
check("bigmodel" in d.ed_base.text(), d.ed_base.text())
check(d.ed_model.text() == "glm-4.5", d.ed_model.text())
check("id.secret" in d.lbl_note.text() or "id.secret" in d.ed_key.placeholderText(),
      f"智谱没提示 Key 形态：{d.lbl_note.text()} / {d.ed_key.placeholderText()}")
ok.append("切到智谱：端点、模型、Key 形态提示一起换")

# 智谱的 Key 不该被 sk- 规则拦下来
asked = []
QMessageBox.question = lambda *a, **k: asked.append(a[:3]) or QMessageBox.StandardButton.Yes
d.ed_key.setText("0123456789abcdef0123456789abcdef.SECRET0123456789")
d._on_ok()
check(not asked, f"合法的智谱 Key 被拦了：{asked}")
check(config.current_provider_id() == "zhipu", config.current_provider_id())
body = config.ENV_FILE.read_text(encoding="utf-8")
check("ZHIPU_API_KEY=" in body, body)
ok.append("智谱 id.secret 形式的 Key 能直接保存，不被 sk- 前缀误拦")

# 切回 DeepSeek：端点回来，Key 输入框清空（那家还没配）
d.combo_provider.setCurrentIndex(d.combo_provider.findData("deepseek"))
check(d.ed_base.text() == "https://api.deepseek.com", d.ed_base.text())
check(d.ed_key.text() == "", f"DeepSeek 没配 Key 却显示了：{d.ed_key.text()!r}")
ok.append("切回 DeepSeek 时端点复位、Key 框不串台")

# ---------- 3) 本地 Ollama：不填 Key 也能保存 ----------
reset()
d2 = ApiKeyDialog(None, first_run=True, provider_id="ollama")
check(d2.provider.id == "ollama", d2.provider.id)
check(not d2.btn_apply.isVisible(),
      f"Ollama 不需要 Key，不该显示申请按钮：{d2.btn_apply.text()}")
check(d2.lbl_apply.text() == "",
      f"Ollama 不该显示申请提示：{d2.lbl_apply.text()}")
warned = []
QMessageBox.warning = lambda *a, **k: warned.append(a)
QMessageBox.question = lambda *a, **k: asked.append(a[:3]) or QMessageBox.StandardButton.Yes
asked.clear()
d2.ed_key.setText("")
d2._on_ok()
check(not warned, f"Ollama 留空 Key 却被拦：{warned}")
check(config.current_provider_id() == "ollama", config.current_provider_id())
ok.append("本地 Ollama 留空 Key 可以保存")

# ---------- 4) 自定义档：端点/模型必填 ----------
reset()
d3 = ApiKeyDialog(None, first_run=True, provider_id="custom")
check(d3.provider.id == "custom", d3.provider.id)
warned.clear()
d3.ed_key.setText("any-token-1234567890")
d3.ed_base.setText("")
d3.ed_model.setText("")
d3._on_ok()
check(len(warned) == 1 and "端点" in "".join(str(x) for x in warned[0]),
      f"自定义档空端点没拦：{warned}")
check(config.current_provider_id() == "deepseek", "空端点却把供应商切走了")
ok.append("自定义档缺端点/模型时拦下并给出提示")

# 填全之后能存
warned.clear()
asked.clear()
d3.ed_base.setText("http://127.0.0.1:8080/v1")
d3.ed_model.setText("my-local-model")
d3.ed_key.setText("any-token-1234567890")
d3._on_ok()
check(not warned, f"填全了还被拦：{warned}")
check(config.current_provider_id() == "custom", config.current_provider_id())
check(config.base_url() == "http://127.0.0.1:8080/v1", config.base_url())
check(config.model() == "my-local-model", config.model())
ok.append("自定义端点与模型名持久化到用户目录")

# ---------- 5) 设置页读得到当前供应商 ----------
reset()
sd = SettingsDialog(None)
sd.load()
check("DeepSeek" in sd.lbl_provider.text(), sd.lbl_provider.text())
check("deepseek-flash" in sd.lbl_provider.text(), sd.lbl_provider.text())
config.save_provider("moonshot")
sd.load()
check("Kimi" in sd.lbl_provider.text(), sd.lbl_provider.text())
ok.append("设置页的「当前供应商」跟随实际配置刷新")

# ---------- 6) 非自定义档的端点/模型覆盖能存住，并在界面读回 ----------
reset()
d4 = ApiKeyDialog(None, first_run=True)
d4.ed_key.setText("sk-" + "x" * 48)
d4.ed_base.setText("https://proxy.example/v1")
d4.ed_model.setText("my-chat")
d4._on_ok()
check(config.base_url() == "https://proxy.example/v1", config.base_url())
check(config.model() == "my-chat", config.model())
d5 = ApiKeyDialog(None, first_run=True)
check(d5.ed_base.text() == "https://proxy.example/v1", d5.ed_base.text())
check(d5.ed_model.text() == "my-chat", d5.ed_model.text())
ok.append("非自定义档的端点/模型覆盖持久，且新对话框能读回")

print("\n断言 %d 项全过：" % _n[0])
for m in ok:
    print("  ✓", m)
if bad:
    print("\n失败 %d 项" % len(bad))
    sys.exit(1)
print("\n全绿")
