"""模型供应商档案：把「换一家模型」收敛成换 base_url + model 两件事。

为什么能这么省事：项目所有 API 调用都走 OpenAI 兼容协议
（`openai.OpenAI(base_url=...).chat.completions.create`），而 DeepSeek、
Moonshot、通义、智谱、硅基流动、OpenRouter、本地 Ollama / vLLM 全都提供
同一套 `/v1/chat/completions`。所以供应商差异只在四五个参数上，不需要
为每家写一个适配器。

但「只是两件事」是错觉，下面这些必须随档案一起走，否则换一家就翻车：

1. **Key 的变量名**。各家前缀不同（`sk-` / `AIza` / `id.secret`），把一家
   的 Key 存进另一家的变量名里，用户查半天不知道为什么 401。
2. **脚本类输出的 token 上限**。8192 是 DeepSeek 的专属上限。换个上限只有
   4096 的模型还沿用 8192，脚本被腰斩在半路，报出来是
   `'(' was never closed` —— v1.1.0 已经为此 debug 过一整晚。
3. **要不要 Key**。本地 Ollama / llama-server 不需要，但 openai SDK 又不
   接受空 key，得填个占位串。
4. **推理模型**。`reasoning_content` 不走 `content`、部分模型不认
   `temperature`。这条留给后续，本档案先标记 `supports_temperature`。

档案是纯数据 + 不可变，运行时被 `config` 读取。用户的选择（供应商 + 各家
端点/模型覆盖）存在用户目录的 `llm.json`：`provider` 与 `overrides[pid]`；
各家 Key 分变量名存在同目录 `.env`。两者都不入库、不随卸载残留。
"""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_PROVIDER_ID = "deepseek"


@dataclass(frozen=True)
class Provider:
    """一家模型的接入参数。新增供应商只需要在这里加一条。"""

    id: str
    label: str                      # 界面显示名
    base_url: str = ""
    model: str = ""
    key_env_names: tuple[str, ...] = ()
    code_max_tokens: int = 8192     # 脚本类输出（生成/修复/改写）的上限
    requires_key: bool = True
    supports_temperature: bool = True
    key_url: str = ""               # 「去申请」按钮跳转
    note: str = ""                  # 界面上的一行说明
    key_hint: str = ""              # Key 形态提示（sk- 开头 / id.secret …）
    key_typical_len: int = 0        # 0 = 不做长度校验


# ── 预置档案 ─────────────────────────────────────────────────────────
# base_url 与默认模型会随厂商调整，用户可在设置里改成任意 OpenAI 兼容端点，
# 所以这里给的是"能开箱即用"的常用值，不是唯一正确值。
PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        Provider(
            id="deepseek",
            label="DeepSeek",
            base_url="https://api.deepseek.com",
            # 2026-07-24 起 deepseek-chat 已停用；2026-09-10 起 deepseek-v4-flash
            # 也降级为兼容别名。当前官方模型名是 deepseek-flash（V4.1 Flash）。
            model="deepseek-flash",
            key_env_names=("DEEPSEEK_API_KEY", "DEEPSEEK_APIKEY", "DEEPSEEK_KEY"),
            code_max_tokens=8192,
            key_url="https://platform.deepseek.com/api_keys",
            key_hint="sk- 开头，后接 32 位十六进制（共 35 位）",
            # DeepSeek 官方格式是 sk- + 32 位小写十六进制 = 35 位。
            # 早期写成 51（那是 OpenAI sk- + 48 字符的尺度），
            # 结果把用户申请到的正常 35 位 Key 误报成"没复制全"。
            key_typical_len=35,
            note="默认供应商；中文理解与 Manim 脚本生成质量稳定，价格低。",
        ),
        Provider(
            id="moonshot",
            label="Moonshot · Kimi",
            base_url="https://api.moonshot.cn/v1",
            model="moonshot-v1-32k",
            key_env_names=("MOONSHOT_API_KEY", "KIMI_API_KEY"),
            code_max_tokens=8192,
            key_url="https://platform.moonshot.cn/console/api-keys",
            key_hint="sk- 开头",
            note="长上下文，适合整章课件；模型名带 -32k / -128k 后缀可换上下文。",
        ),
        Provider(
            id="dashscope",
            label="通义千问 · DashScope",
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
            model="qwen-plus",
            key_env_names=("DASHSCOPE_API_KEY", "QWEN_API_KEY"),
            code_max_tokens=8192,
            key_url="https://bailian.console.aliyun.com/?apiKey=1",
            key_hint="sk- 开头",
            note="走兼容模式端点；qwen-max / qwen-coder-plus 也可填。",
        ),
        Provider(
            id="zhipu",
            label="智谱 GLM",
            base_url="https://open.bigmodel.cn/api/paas/v4",
            model="glm-4.5",
            key_env_names=("ZHIPU_API_KEY", "GLM_API_KEY", "ZHIPUAI_API_KEY"),
            code_max_tokens=4096,
            key_url="https://bigmodel.cn/usercenter/apikeys",
            key_hint="id.secret 形式，不是 sk- 开头",
            note="Key 是「id.secret」两段式，用旧版的字符前缀校验会被误拦。",
        ),
        Provider(
            id="siliconflow",
            label="硅基流动 · SiliconFlow",
            base_url="https://api.siliconflow.cn/v1",
            model="deepseek-ai/DeepSeek-V3",
            key_env_names=("SILICONFLOW_API_KEY",),
            code_max_tokens=8192,
            key_url="https://cloud.siliconflow.cn/account/ak",
            key_hint="sk- 开头",
            note="一个 Key 调多家开源模型，模型名写成 组织/模型 的形式。",
        ),
        Provider(
            id="openrouter",
            label="OpenRouter",
            base_url="https://openrouter.ai/api/v1",
            model="anthropic/claude-sonnet-4",
            key_env_names=("OPENROUTER_API_KEY",),
            code_max_tokens=8192,
            key_url="https://openrouter.ai/keys",
            key_hint="sk-or- 开头",
            note="中转多家的统一入口；模型名带厂商前缀，如 openai/gpt-4o。",
        ),
        Provider(
            id="ollama",
            label="本地 · Ollama",
            base_url="http://127.0.0.1:11434/v1",
            model="qwen2.5-coder:14b",
            key_env_names=("OLLAMA_API_KEY",),
            code_max_tokens=4096,
            requires_key=False,
            key_url="https://ollama.com/download",
            note="本机跑，不联网、不要 Key；先 `ollama serve` 并 pull 好模型。"
                 "代码能力弱的模型容易写出跑不通的 Manim 脚本。",
        ),
        Provider(
            id="custom",
            label="自定义（任意 OpenAI 兼容端点）",
            base_url="",
            model="",
            key_env_names=("MATHVIZ_API_KEY", "OPENAI_API_KEY"),
            code_max_tokens=8192,
            note="填自建 vLLM / llama-server / 代理网关的地址，须以 /v1 结尾。",
        ),
    )
}


def get(provider_id: str | None) -> Provider:
    """按 id 取档案；未知 id 安静退回默认供应商，不要让配置错误把程序搞崩。"""
    if provider_id:
        p = PROVIDERS.get(provider_id.strip().lower())
        if p is not None:
            return p
    return PROVIDERS[DEFAULT_PROVIDER_ID]


def ids() -> list[str]:
    return list(PROVIDERS.keys())
