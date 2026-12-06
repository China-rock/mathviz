"""模型调用封装：知识点提取 / 脚本生成 / 报错修复。

所有请求走 OpenAI 兼容协议，供应商由 config 决定（见 providers.py）。
换一家模型不改这里，只改配置。
"""
import json
import re

from openai import OpenAI

from . import config, prompt
from .domains import (AUTO_DOMAIN, DEFAULT_DOMAIN, OTHER_DOMAIN, get_pack,
                      normalize_key)

# 脚本类输出（生成 / 修复 / 改写）的长度上限。
# 取值统一走 config.code_max_tokens()：DeepSeek 8192，智谱 4096，本地模型更小。
# 旧代码与测试仍引用 llm.CODE_MAX_TOKENS 这个名字，用模块级 __getattr__ 让它
# 每次都取当前值 —— 直接赋值会在 import 时快照成 8192，切到别家后测试和日志
# 里仍是旧数字，与真实发出的请求对不上。
def __getattr__(name: str):
    if name == "CODE_MAX_TOKENS":
        return config.code_max_tokens()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# 端点不需要 Key 时（本地 Ollama / llama-server）占位用。
# openai SDK 不接受空 api_key，但本地服务也不校验它。
_NO_KEY_PLACEHOLDER = "not-needed"

# 部分模型/网关不认 temperature（传了报 400），去掉后重试一次即可。
# 判定必须同时提到 temperature 和"不支持"类词汇：只按 "invalid" 匹配会把
# Invalid API key / invalid model 也误判成温度问题，白烧一次按量付费请求。
_TEMP_UNSUPPORTED_HINTS = (
    "unsupported", "not support", "unknown", "unexpected",
    "invalid", "does not accept",
)


def _temperature_unsupported(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "temperature" in msg and any(h in msg for h in _TEMP_UNSUPPORTED_HINTS)


def _thinking_extra_body(provider, model: str) -> dict:
    """DeepSeek 新模型默认开思考；显式关掉，延续旧 deepseek-chat 的行为。

    官方说明：思考模式默认打开且 effort 默认为 high，此时 temperature 不生效。
    MathViz 的生成提示词依赖 temperature 控节奏，而且不需要思维链——所以只要
    还在用 DeepSeek 自家模型，就明确传 `thinking.type=disabled`。
    用户若把 provider 换成 custom/openrouter，不再插这个参数。
    """
    if provider.id != "deepseek":
        return {}
    return ({"thinking": {"type": "disabled"}}
            if (model or "").strip().lower().startswith("deepseek-") else {})


class LLMError(Exception):
    pass


class NoMathContentError(LLMError):
    """文档里没有该学科可可视化的知识点（可能文档内容与该学科无关）。"""


def _client() -> OpenAI:
    p = config.current_provider()
    key = config.get_api_key()
    if not key:
        if p.requires_key:
            raise LLMError(
                f"未找到 {p.label} 的 API Key。请在「选项 → 模型」里填入，"
                f"或设置环境变量 {' / '.join(p.key_env_names)}，"
                f"或在 mathviz/.env 中写入 {p.key_env_names[0]}=..."
            )
        key = _NO_KEY_PLACEHOLDER
    base = config.base_url()
    if not base:
        raise LLMError(
            f"{p.label} 还没填端点地址（base_url）。"
            "请在「选项 → 模型」里填一个以 /v1 结尾的 OpenAI 兼容地址。")
    return OpenAI(api_key=key, base_url=base)


def _completion(messages: list[dict], temperature: float, max_tokens: int):
    """统一的请求出口：处理 temperature 不被支持时的降级重试。"""
    client = _client()
    p = config.current_provider()
    model = config.model()
    kwargs = {"model": model, "messages": messages,
              "max_tokens": max_tokens}
    extra = _thinking_extra_body(p, model)
    if extra:
        kwargs["extra_body"] = extra
    if p.supports_temperature:
        kwargs["temperature"] = temperature
    try:
        return client.chat.completions.create(**kwargs)
    except Exception as e:
        # 有些模型/网关不认 temperature，直接 400。这类错误与温度无关，
        # 去掉它重试一次即可，不必让用户去改配置。
        if "temperature" in kwargs and _temperature_unsupported(e):
            kwargs.pop("temperature", None)
            try:
                return client.chat.completions.create(**kwargs)
            except Exception as e2:
                raise LLMError(f"{p.label} 调用失败: {e2}") from e2
        raise LLMError(f"{p.label} 调用失败: {e}") from e


def chat(system: str, user: str, temperature: float = 0.7, max_tokens: int = 4096) -> str:
    resp = _completion(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        temperature, max_tokens)
    choice = resp.choices[0]
    content = choice.message.content
    if getattr(choice, "finish_reason", None) == "length":
        # 绝不能把半截脚本当成品往下传：截断处往往少一个右括号，
        # 下游静态检查只会报"第 N 行 '(' 未闭合"，看着像 AI 写错了代码，
        # 实际上是被长度上限切断了（debug 过一整晚的那种坑）。
        raise LLMError(
            f"模型输出达到长度上限（max_tokens={max_tokens}）被截断，内容不完整。"
            "请重试；脚本过长时可先删减几段再让它改")
    if not content:
        raise LLMError(f"{config.provider_label()} 返回了空内容")
    return content.strip()


def chat_messages(system: str, messages: list[dict],
                  temperature: float = 0.7, max_tokens: int = 4096) -> str:
    """多轮对话版 chat：messages = [{"role": "user"/"assistant", "content": ...}]。"""
    resp = _completion(
        [{"role": "system", "content": system}, *messages],
        temperature, max_tokens)
    choice = resp.choices[0]
    content = choice.message.content
    if getattr(choice, "finish_reason", None) == "length":
        # 与 chat() 同理：半截对话历史比没有更糟，后面每轮都带着残缺上下文
        raise LLMError(
            f"模型输出达到长度上限（max_tokens={max_tokens}）被截断，内容不完整。"
            "请重试；多轮对话过长时可先精简历史消息")
    if not content:
        raise LLMError(f"{config.provider_label()} 返回了空内容")
    return content.strip()


def strip_code_fence(text: str) -> str:
    """去掉 markdown 围栏与首尾空白；容忍模型偶尔不听话。"""
    text = text.strip()
    m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1)
    elif text.startswith("```"):
        # 围栏没闭合 = 输出在后半截被切了。至少剥掉开头那行，
        # 否则静态检查会先指着 "```python" 报语法错，把真正的问题藏起来。
        text = re.sub(r"^```[\w-]*[ \t]*\r?\n?", "", text, count=1)
    return text.strip()


_CLASS_RE = re.compile(r"^class\s+(\w+)\s*\(([^)]*)\)\s*:", re.M)


def force_scene_name(code: str, scene_name: str) -> str:
    """确保脚本里那个 Scene 子类就叫 scene_name。

    AI 时不时自作主张起名（DemoScene / MainScene / 随手一个 X），而我们是按
    scene_name 去调 manim 的 —— 名字对不上就会被判"未找到 Scene 类"，
    白白触发一轮自修复（多一次 API 调用 + 多等几十秒）。
    脚本通常只有一个类，直接改名最省事；类不止一个时不动手，交给静态检查报错。
    """
    if not code or not scene_name:
        return code
    if re.search(rf"^class\s+{re.escape(scene_name)}\s*\(", code, re.M):
        return code
    matches = list(_CLASS_RE.finditer(code))
    scene_classes = [m for m in matches if "Scene" in m.group(2)]
    if len(matches) != 1 or len(scene_classes) != 1:
        return code
    m = scene_classes[0]
    return code[:m.start(1)] + scene_name + code[m.end(1):]


def _parse_json_array(text: str, subject: str = "数学",
                      with_domain: bool = False) -> list:
    """解析 AI 给出的知识点数组。

    with_domain=True（全能检测）时额外保留 domain 字段，供后续按学科分流；
    识别不了的标注归到 other —— 宁可走通用技法，也别把跨学科内容塞进数学包。
    """
    text = text.strip()
    m = re.search(r"```(?:json)?\s*\n(.*?)```", text, re.DOTALL)
    if m:
        text = m.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        m = re.search(r"\[.*\]", text, re.DOTALL)
        if not m:
            raise LLMError("知识点提取结果不是合法 JSON") from exc
        try:
            data = json.loads(m.group(0))
        except json.JSONDecodeError as exc2:
            # 抠出来的片段也可能是坏的（AI 把两个数组拼在一起之类），
            # 一样要转成 LLMError，别让裸 JSONDecodeError 冒到界面上
            raise LLMError("知识点提取结果不是合法 JSON") from exc2
    if not isinstance(data, list):
        raise LLMError("知识点提取结果不是数组")
    points = []
    for item in data:
        if isinstance(item, dict) and item.get("title"):
            point = {
                "title": str(item["title"]),
                "description": str(item.get("description", "")),
                "level": str(item.get("level", "")),
            }
            if with_domain:
                point["domain"] = (
                    normalize_key(str(item.get("domain", ""))) or OTHER_DOMAIN)
            points.append(point)
    if not points:
        raise NoMathContentError(
            f"没有从中提取到{subject}知识点。可能这份文档不属于可可视化的范畴，"
            f"或缺少适合做动画的对象——仅仅含有数字和百分比是不够的。"
            f"请换一份内容更适合的课件再试。"
        )
    return points


def extract_points(course_text: str, domain: str = DEFAULT_DOMAIN) -> list[dict]:
    """课件文本 -> [{title, description, level[, domain]}, ...]

    全能档（auto）会让 AI 逐条标注学科，domain 字段一路带到 UI 做分流。
    """
    pack = get_pack(domain)
    text = course_text[:config.MAX_COURSETEXT_CHARS]
    raw = chat(pack.extract_system, text, temperature=0.3, max_tokens=3000)
    return _parse_json_array(
        raw, subject=pack.subject,
        with_domain=(str(domain).strip().lower() == AUTO_DOMAIN))


def plan_content(history: list[dict], course_text: str,
                 domain: str = DEFAULT_DOMAIN) -> str:
    """对话式策划：根据课件（可为空）与对话历史，给出/更新"呈现清单"。

    history 不含刚发出的这条消息以外的系统消息；调用方把用户最新消息
    放在 history 末尾一起传进来。
    """
    pack = get_pack(domain)
    # 只保留 user/assistant 消息，每条截断，总条数封顶，防上下文爆炸
    trimmed = []
    for m in history[-12:]:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            trimmed.append({"role": m["role"],
                            "content": str(m["content"])[:1500]})
    latest = ""
    if trimmed and trimmed[-1]["role"] == "user":
        latest = trimmed.pop()["content"]
    system = pack.plan_system or prompt.PLAN_SYSTEM
    user = prompt.PLAN_USER_TEMPLATE.format(
        context=course_text[:4000] or "（无课件，请围绕用户想学的知识点直接策划）",
        history="\n".join(
            f"{'用户' if m['role'] == 'user' else '策划'}：{m['content']}"
            for m in trimmed) or "（无）",
        message=latest or "（请给出这份内容的呈现清单）",
    )
    return chat(system, user, temperature=0.5, max_tokens=2000)


_TOPIC_FALLBACK = "自定义动画"
_TOPIC_MAX_CHARS = 20


def _clean_topic(raw: str) -> str:
    """把模型返回的标题收拾干净：去围栏、去引号书名号、去句末标点、限长。"""
    text = strip_code_fence(raw).strip()
    for ch in ("《", "》", "「", "」", "【", "】", "\"", "'", "`", "*"):
        text = text.replace(ch, "")
    text = text.splitlines()[0].strip() if text else ""
    text = text.strip("。，、；：！？.,;:!? \t-—_")
    # 模型偶尔仍会带一句说明（"知识点：导数的定义"），取冒号后那段
    for sep in ("：", ":", "->", "→"):
        if sep in text and len(text.split(sep)[-1].strip()) >= 2:
            text = text.split(sep)[-1].strip()
            break
    if not text:
        return _TOPIC_FALLBACK
    return text[:_TOPIC_MAX_CHARS]


def summarize_topic(user_text: str, domain: str = DEFAULT_DOMAIN) -> str:
    """把用户口语化的需求提炼成一个简短知识点名（用于脚本与成片命名）。

    失败时向上抛 LLMError，调用方自行决定退回策略 —— 标题不该阻断生成流程。
    """
    pack = get_pack(domain)
    raw = chat(prompt.TOPIC_SYSTEM + f"\n学科：{pack.subject}。",
               prompt.TOPIC_USER_TEMPLATE.format(text=(user_text or "")[:1500]),
               temperature=0.2, max_tokens=64)
    return _clean_topic(raw)


def generate_script(title: str, description: str, level: str,
                    context: str, scene_name: str,
                    domain: str = DEFAULT_DOMAIN, plan: str = "") -> str:
    pack = get_pack(domain)
    user = prompt.GENERATE_USER_TEMPLATE.format(
        title=title, description=description, level=level or "未指定",
        plan=plan.strip() or "（无 —— 请自行安排合理的教学叙事结构）",
        context=context[:4000] or "（无）", scene_name=scene_name,
    )
    return strip_code_fence(chat(pack.generate_system, user,
                                 temperature=0.6, max_tokens=config.code_max_tokens()))


def fix_script(code: str, error_tail: str, scene_name: str,
               domain: str = DEFAULT_DOMAIN) -> str:
    """按报错修脚本。必须给足输出长度 —— 修复要吐回整份脚本，
    11877 字符的脚本按 4096 token 上限必然被腰斩（v1.1.0 踩过的坑）。"""
    pack = get_pack(domain)
    user = prompt.FIX_USER_TEMPLATE.format(
        scene_name=scene_name, code=code, error_tail=error_tail[-3500:]
    )
    return strip_code_fence(chat(pack.fix_system, user,
                                 temperature=0.2, max_tokens=config.code_max_tokens()))


def revise_script(code: str, request: str, scene_name: str,
                  domain: str = DEFAULT_DOMAIN) -> str:
    """代码修改模式：按用户的画面效果要求直接改现有脚本（不重新策划清单）。"""
    user = prompt.REVISE_USER_TEMPLATE.format(
        scene_name=scene_name, code=code, request=request
    )
    return strip_code_fence(chat(prompt.REVISE_SYSTEM, user,
                                 temperature=0.4, max_tokens=config.code_max_tokens()))
