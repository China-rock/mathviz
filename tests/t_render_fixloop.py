"""渲染失败处理：输出截断防护 / 修复后必须重校验 / 诊断条目（offscreen，不联网）。

对应 2026-11-07 那次实跑日志暴露的三个问题：
1. 修复输出被 4096 token 切断 → 脚本腰斩，报 "'(' was never closed"
2. 修完没再校验就渲染 → 白跑一次 manim
3. 诊断库不认识 zip() argument 2 is shorter
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJ = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, PROJ)

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core import diagnose, llm, validator  # noqa: E402
import app.ui.main_window as mw  # noqa: E402

ok = []
app = QApplication([])

# ---------- 1) 脚本类输出给足长度上限 ----------
assert llm.CODE_MAX_TOKENS >= 8192, llm.CODE_MAX_TOKENS
captured = {}


def _fake_chat(system, user, temperature=0.7, max_tokens=4096):
    captured["max_tokens"] = max_tokens
    return "class S(Scene):\n    pass\n"


_orig_chat = llm.chat
llm.chat = _fake_chat
try:
    llm.generate_script("t", "d", "", "", "S")
    assert captured["max_tokens"] == llm.CODE_MAX_TOKENS, captured
    llm.fix_script("code", "err", "S")
    assert captured["max_tokens"] == llm.CODE_MAX_TOKENS
    llm.revise_script("code", "req", "S")
    assert captured["max_tokens"] == llm.CODE_MAX_TOKENS
finally:
    llm.chat = _orig_chat
ok.append("生成 / 修复 / 改写都用 8192 token 上限（原来 4096 会腰斩长脚本）")

# ---------- 2) 截断防护：finish_reason=length 必须抛错，不能静默返回半截 ----------
class _FakeChoice:
    finish_reason = "length"
    message = type("M", (), {"content": "class S(Scene):\n    def construct(self):\n        self.play(Create(axes"})()


class _FakeResp:
    choices = [_FakeChoice()]


class _FakeClient:
    class chat:
        class completions:
            @staticmethod
            def create(**kw):
                return _FakeResp()


_orig_client = llm._client
llm._client = lambda: _FakeClient()
try:
    try:
        llm.chat("s", "u", max_tokens=8192)
        raise AssertionError("截断时应当抛 LLMError")
    except llm.LLMError as e:
        assert "截断" in str(e), e
finally:
    llm._client = _orig_client
ok.append("模型输出被截断时明确报错（不再把半截脚本当成品）")

# ---------- 3) 围栏没闭合（就是截断的样子）也要剥掉开头 ----------
assert llm.strip_code_fence("```python\nimport manim\n").startswith("import manim")
assert "```" not in llm.strip_code_fence("```python\nclass S: pass")
assert llm.strip_code_fence("```python\nx = 1\n```") == "x = 1"
ok.append("未闭合代码围栏不会把 ```python 当成脚本第一行")

# ---------- 4) 修复完必须重新校验：修不好就不再拿去渲染 ----------
calls = {"render": 0, "fix": 0}
_orig = (mw.validator.check, mw.renderer.render, mw.llm.fix_script, mw.llm.fix_script)

state = {"checks": 0}


def fake_check(code, scene):
    state["checks"] += 1
    return (True, "") if state["checks"] == 1 else (False, "第 250 行：'(' was never closed")


def fake_render(code, *a, **k):
    calls["render"] += 1
    return False, None, "ValueError: zip() argument 2 is shorter than argument 1"


def fake_fix(code, err, *a, **k):
    calls["fix"] += 1
    return "class S(Scene):\n    def construct(self):\n        self.play(Create(axes"   # 依旧语法错


mw.validator.check = fake_check
mw.renderer.render = fake_render
mw.llm.fix_script = fake_fix
try:
    w = mw.RenderWorker("class S(Scene): pass", "S", "low")
    logs = []
    w.log.connect(logs.append)
    w._run()
finally:
    mw.validator.check, mw.renderer.render, mw.llm.fix_script = _orig[0], _orig[1], _orig[3]

assert calls["render"] == 1, f"语法错不该再送去渲染，实际渲染了 {calls['render']} 次"
# 1 次（渲染失败后）+ 2 次（内层上限）= 3 次修复请求；关键是渲染只跑了一次
assert calls["fix"] == 3, f"修复次数不对：{calls['fix']}"
assert any("修了两次仍未通过" in ln for ln in logs), logs
ok.append("修复版语法仍错时停止重试，不再白跑一次 manim")

# ---------- 5) 修复失败（返回 None）时立刻收手 ----------
calls["render"] = 0
mw.validator.check = lambda code, scene: (False, "第 250 行：'(' was never closed")
mw.renderer.render = fake_render
mw.llm.fix_script = lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("没 Key"))
try:
    w2 = mw.RenderWorker("class S(Scene): pass", "S", "low")
    logs2 = []
    w2.log.connect(logs2.append)
    w2._run()
finally:
    mw.validator.check, mw.renderer.render = _orig[0], _orig[1]
assert calls["render"] == 0
assert any("跳过自动修复" in ln or "自动修复失败" in ln for ln in logs2), logs2
ok.append("修不了（没 Key / 调用失败）时直接停下，不硬渲染")

# ---------- 6) 诊断库认得这个 zip 错误 ----------
CODE = """class S(Scene):
    def construct(self):
        self.play(FadeOut(VGroup(ax, curve, txt)))
"""
ds = diagnose.diagnose("ValueError: zip() argument 2 is shorter than argument 1", CODE)
titles = [d.title for d in ds]
assert any("动态对象" in t for t in titles), titles
assert any("FadeOut" in d.evidence for d in ds), [d.evidence for d in ds]
ok.append("诊断库能翻译「zip() argument 2 is shorter」并定位到 FadeOut 行")

# ---------- 7) 提示词把两条经验写进去了 ----------
from app.core import prompt  # noqa: E402
assert "clear_updaters" in prompt._LAYOUT_RULE
assert "完整" in prompt.FIX_USER_TEMPLATE and "不要用" in prompt.FIX_USER_TEMPLATE
ok.append("提示词补了 always_redraw 清场规则 + 修复必须输出完整脚本")

# ---------- 8) 渲染环境开 UTF-8 模式（防日志中文乱码） ----------
from app.core import renderer  # noqa: E402
env = renderer._build_env(lambda s: None)
assert env.get("PYTHONUTF8") == "1"
assert env.get("PYTHONIOENCODING") == "utf-8"
ok.append("manim 子进程带 PYTHONUTF8=1 + PYTHONIOENCODING=utf-8")

# ---------- 9) 真实语法错能被 validator 抓到（回归保护） ----------
bad = "class S(Scene):\n    def construct(self):\n        self.play(Create(axes"
good, msg = validator.check(bad, "S")
assert not good and "250" not in msg
ok.append("截断脚本会被静态检查挡下（'(' was never closed）")

print("\n".join("  ✓ " + s for s in ok))
print(f"\n渲染失败处理：{len(ok)} 项通过")
