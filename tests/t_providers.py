"""多模型供应商：切换供应商后 base_url / model / Key / token 上限都要跟着走。

背景：所有调用都走 OpenAI 兼容协议，换模型本质只是换 base_url + model 两件事。
但 "两件事之外" 还有几处会咬人 —— Key 的变量名、脚本类输出的 token 上限、
某些端点根本不要 Key —— 这个测试就是盯这些。
"""
import json
import os
import sys
import tempfile

PROJ = str(__import__("pathlib").Path(__file__).resolve().parents[1])
sys.path.insert(0, PROJ)

TMP = tempfile.mkdtemp(prefix="providers_")
os.environ["MATHVIZ_USER_DIR"] = TMP
# 环境里可能残留真实配置，全部清掉，保证从 "全新安装" 起算
for _k in ("MATHVIZ_PROVIDER", "MATHVIZ_BASE_URL", "MATHVIZ_MODEL",
           "MATHVIZ_CODE_MAX_TOKENS", "MATHVIZ_API_KEY_ENV_NAME",
           "DEEPSEEK_API_KEY_ENV_NAME", "DEEPSEEK_API_KEY",
           "DEEPSEEK_APIKEY", "DEEPSEEK_KEY", "MOONSHOT_API_KEY",
           "DASHSCOPE_API_KEY", "ZHIPU_API_KEY", "OPENROUTER_API_KEY",
           "SILICONFLOW_API_KEY", "OLLAMA_API_KEY"):
    os.environ.pop(_k, None)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core import config, feedback, llm, providers  # noqa: E402

# 开发态的 .env 会作为 fallback 被读到（里面可能有真实 Key 和自定义变量名），
# 那样测出来的就不是"全新安装"的行为了。指到隔离目录外的空路径。
config.ENV_FILE_FALLBACK = config.DATA_DIR / ".env.example.none"

ok, bad = [], []
_n = [0]


def check(cond, msg):
    _n[0] += 1
    if not cond:
        bad.append(msg)
        print("  ✗", msg)


def reset_env():
    """回到 "没配过" 的状态，只留隔离目录。"""
    for _k in ("MATHVIZ_PROVIDER", "MATHVIZ_BASE_URL", "MATHVIZ_MODEL",
               "MATHVIZ_CODE_MAX_TOKENS", "MATHVIZ_API_KEY_ENV_NAME"):
        os.environ.pop(_k, None)
    if config.ENV_FILE.exists():
        config.ENV_FILE.unlink()


# ---------- 1) 档案表本身是完整的 ----------
check(len(providers.PROVIDERS) >= 6, f"预置供应商太少：{len(providers.PROVIDERS)}")
for p in providers.PROVIDERS.values():
    check(bool(p.id and p.label), f"{p} 缺 id/label")
    check(p.key_env_names and all(p.key_env_names), f"{p.id} 没有 Key 变量名")
    check(p.code_max_tokens >= 1024, f"{p.id} 的 token 上限离谱：{p.code_max_tokens}")
    if p.id != "custom":
        check(p.base_url.startswith("http"), f"{p.id} 的 base_url 不是 URL：{p.base_url}")
        check(bool(p.model), f"{p.id} 没有默认模型")
ok.append(f"预置 {len(providers.PROVIDERS)} 个供应商档案，字段齐全")

# ---------- 2) 默认仍是 DeepSeek，行为与升级前一致 ----------
reset_env()
check(config.current_provider().id == "deepseek", config.current_provider().id)
check(config.base_url() == "https://api.deepseek.com", config.base_url())
check(config.model() == "deepseek-flash", config.model())
check(config.requires_api_key(), "DeepSeek 应该要 Key")
check(config.code_max_tokens() >= 8192,
      f"默认 token 上限低于 8192，会重新踩截断坑：{config.code_max_tokens()}")
check(llm.CODE_MAX_TOKENS >= 8192, llm.CODE_MAX_TOKENS)
ok.append("默认供应商仍是 DeepSeek，端点/模型/token 上限与升级前一致")

# ---------- 3) 换供应商：端点、模型、Key 变量名一起换 ----------
config.save_provider("moonshot")
check(config.current_provider().id == "moonshot", config.current_provider().id)
check("moonshot" in config.base_url(), config.base_url())
check(config.model() != "deepseek-flash", config.model())
check("MOONSHOT_API_KEY" in config.api_key_var_names(), config.api_key_var_names())
check(config.provider_label() != "DeepSeek", config.provider_label())
ok.append(f"切到 {config.provider_label()}：{config.base_url()} / {config.model()}")

# ---------- 4) 换到别家后，绝不偷读 DeepSeek 的 Key ----------
reset_env()
config.save_api_key("sk-" + "d" * 48, provider_id="deepseek")
env_body = config.ENV_FILE.read_text(encoding="utf-8")
check("DEEPSEEK_API_KEY=sk-" in env_body, env_body)
config.save_provider("moonshot")
check(config.get_api_key() is None,
      f"Moonshot 下读到了别家的 Key：{config.get_api_key()}")
check("未找到" in config.api_key_source(), config.api_key_source())

# 存 Moonshot 的 Key，旧的那行不能被抹掉
config.save_api_key("sk-" + "m" * 48)
env_body = config.ENV_FILE.read_text(encoding="utf-8")
check("sk-" + "m" * 48 in env_body, "Moonshot Key 没写进去")
check("sk-" + "d" * 48 in env_body, "换 Key 时把 DeepSeek 的 Key 抹掉了")
check(config.get_api_key() == "sk-" + "m" * 48, config.get_api_key())

# 切回 DeepSeek，原来的 Key 应该还在
config.save_provider("deepseek")
check(config.get_api_key() == "sk-" + "d" * 48,
      f"切回 DeepSeek 后找不回原 Key：{config.get_api_key()}")
ok.append("各家 Key 分变量名存放、互不覆盖，切回来还能用")

# ---------- 5) 本地模型：不要 Key 也能构造客户端 ----------
reset_env()
config.save_provider("ollama")
check(not config.requires_api_key(), "Ollama 不该强制要求 Key")
check(config.get_api_key() is None, "隔离目录里不该有 Key")
try:
    client = llm._client()
    check(client is not None, "Ollama 无 Key 时构造客户端失败")
    ok.append("本地 Ollama 无 Key 也能起客户端（占位 key）")
except Exception as exc:
    check(False, f"Ollama 无 Key 时抛了异常：{exc}")

# ---------- 6) 有 Key 要求的供应商，缺 Key 要给出可读错误 ----------
config.save_provider("deepseek")
try:
    llm._client()
    check(False, "没 Key 却成功构造了客户端")
except llm.LLMError as exc:
    msg = str(exc)
    check("DeepSeek" in msg, f"错误信息没点出是哪家：{msg}")
    check("API Key" in msg, f"错误信息没提 API Key：{msg}")
ok.append("缺 Key 时报错点明供应商，不再写死 DeepSeek 文案")

# ---------- 7) .env 能覆盖端点 / 模型 / token 上限 ----------
reset_env()
os.environ["MATHVIZ_BASE_URL"] = "https://example.com/v1"
os.environ["MATHVIZ_MODEL"] = "my-model"
os.environ["MATHVIZ_CODE_MAX_TOKENS"] = "2048"
check(config.base_url() == "https://example.com/v1", config.base_url())
check(config.model() == "my-model", config.model())
check(config.code_max_tokens() == 2048, config.code_max_tokens())
os.environ.pop("MATHVIZ_BASE_URL")
os.environ.pop("MATHVIZ_MODEL")
os.environ.pop("MATHVIZ_CODE_MAX_TOKENS")
ok.append("MATHVIZ_BASE_URL / MATHVIZ_MODEL / MATHVIZ_CODE_MAX_TOKENS 可覆盖")

# ---------- 8) 未知供应商 id 不炸，退回默认 ----------
reset_env()
os.environ["MATHVIZ_PROVIDER"] = "no-such-vendor"
try:
    check(config.current_provider().id == "deepseek", config.current_provider().id)
    ok.append("未知供应商 id 安静退回 DeepSeek")
except Exception as exc:
    check(False, f"未知供应商把程序搞崩了：{exc}")
os.environ.pop("MATHVIZ_PROVIDER")

# ---------- 9) 自定义端点字段可空，但要有明确提示 ----------
reset_env()
custom = providers.get("custom")
check(custom is not None, "没有「自定义」档案")
check(custom.base_url == "", f"自定义端点不该预填：{custom.base_url}")
ok.append("自定义档案留空 base_url/model，由用户填写")

# ---------- 10) 端点/模型覆盖按家分键：存得下、切得走、切得回 ----------
reset_env()
config.save_provider("deepseek", base_url="https://proxy.example/v1", model="my-chat")
check(config.base_url() == "https://proxy.example/v1", config.base_url())
check(config.model() == "my-chat", config.model())
cfg = json.loads(config.PROVIDER_FILE.read_text(encoding="utf-8"))
check(cfg.get("overrides", {}).get("deepseek", {}).get("base_url")
      == "https://proxy.example/v1", cfg)
config.save_provider("moonshot")
check(config.base_url() == "https://api.moonshot.cn/v1",
      f"切家串台了：{config.base_url()}")
config.save_provider("deepseek")
check(config.base_url() == "https://proxy.example/v1",
      f"切回来覆盖丢了：{config.base_url()}")
config.save_provider("deepseek", base_url="", model="")
check(config.base_url() == "https://api.deepseek.com", config.base_url())
check(config.model() == "deepseek-flash", config.model())
ok.append("覆盖按家分键：存得下、切得走、切得回、显式清空可恢复默认")

# ---------- 11) CODE_MAX_TOKENS 是活值，不是 import 时快照 ----------
reset_env()
check(llm.CODE_MAX_TOKENS == 8192, llm.CODE_MAX_TOKENS)
config.save_provider("zhipu")
check(llm.CODE_MAX_TOKENS == 4096,
      f"切智谱后常量仍是旧值：{llm.CODE_MAX_TOKENS}")
ok.append("llm.CODE_MAX_TOKENS 随当前供应商实时变化")

# ---------- 12) temperature 降级只认精确错误 ----------
check(not llm._temperature_unsupported(Exception("Invalid API key provided")),
      "Invalid API key 被误判成 temperature 不支持，会白烧一次请求")
check(not llm._temperature_unsupported(Exception("invalid model name")),
      "invalid model 被误判成 temperature 不支持")
check(llm._temperature_unsupported(Exception("unsupported parameter: temperature")),
      "真正的 temperature 不支持没识别出来")
ok.append("错误降级收窄：Invalid API key / invalid model 不再触发重试")

# ---------- 13) chat_messages 也拦截长度截断 ----------
class _FakeMsg:
    content = "半截回复"


class _FakeChoice:
    message = _FakeMsg()
    finish_reason = "length"


class _FakeResp:
    choices = [_FakeChoice()]


_orig_completion = llm._completion
llm._completion = lambda *a, **k: _FakeResp()
try:
    try:
        llm.chat_messages("system", [{"role": "user", "content": "hi"}])
        check(False, "chat_messages 没拦住截断")
    except llm.LLMError:
        check(True, "chat_messages 截断检查")
    ok.append("chat_messages 遇到 length 截断会明确报错")
finally:
    llm._completion = _orig_completion

# ---------- 14) DeepSeek 默认模型：显式关闭思考，别家不插 extra_body ----------
reset_env()
config.save_provider("deepseek")   # 上一节切到了智谱，reset_env 不清供应商
_captured = []


class _OkMsg:
    content = "ok"


class _OkChoice:
    message = _OkMsg()
    finish_reason = None


class _OkResp:
    choices = [_OkChoice()]


class _FakeCompletions:
    def create(self, **kwargs):
        _captured.append(kwargs)
        return _OkResp()


class _FakeClient:
    chat = type("_Chat", (), {"completions": _FakeCompletions()})()


_orig_client = llm._client
llm._client = lambda: _FakeClient()
try:
    check(config.model() == "deepseek-flash", config.model())
    llm.chat("system", "user")
    check(_captured[-1]["extra_body"] == {"thinking": {"type": "disabled"}},
          f"DeepSeek 没关思考：{_captured[-1]}")
    check("temperature" in _captured[-1], "关思考后 temperature 应保留")
    config.save_provider("moonshot")
    llm.chat("system", "user")
    check("extra_body" not in _captured[-1],
          f"别家被塞了 DeepSeek 的思考参数：{_captured[-1]}")
finally:
    llm._client = _orig_client
ok.append("DeepSeek 显式关思考且保留 temperature；别家不插 extra_body")

print("\n断言 %d 项全过：" % _n[0])
for m in ok:
    print("  ✓", m)
if bad:
    print("\n失败 %d 项" % len(bad))
    sys.exit(1)
print("\n全绿")
