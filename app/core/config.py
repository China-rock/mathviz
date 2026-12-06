"""全局配置：API Key 解析、模型供应商、路径规划。

模型供应商（换一家模型 = 换 base_url + model）：
  1. 环境变量 MATHVIZ_PROVIDER（开发/CI 用）
  2. llm.json（界面里选的，见 save_provider）
  3. 默认 DeepSeek

Key 的查找顺序：
  1. 环境变量（名字随供应商走，DeepSeek 默认 DEEPSEEK_API_KEY 等）
  2. .env 文件里的同名键

若你的 Key 存放在一个自定义名字的环境变量里，在 .env 中写一行
`MATHVIZ_API_KEY_ENV_NAME=你的变量名` 即可（.env 不入库，不会泄漏名字）。
"""
import json
import os
import sys
import tempfile
from pathlib import Path

from . import providers

IS_FROZEN = getattr(sys, "frozen", False)   # True = 运行在打包出来的 exe 里


def _app_dir() -> Path:
    """程序资源目录（只读）：图标、内置素材、README。

    打包后代码在 _internal 里（onefile 则是临时解包目录），不是项目根目录了，
    所以不能再用 __file__ 往上推两级。
    """
    if IS_FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


APP_DIR = _app_dir()
PROJECT_ROOT = APP_DIR          # 旧名字保留：现在指"只读资源根"，别再往里写东西


def _data_dir() -> Path:
    """可写数据目录：API Key、成片、日志、缓存、版本快照。

    打包后程序目录很可能是只读的（装到 Program Files），往里写会直接 PermissionError，
    所以这些一律落到用户目录；开发时仍是项目根，行为与以前完全一致。
    """
    override = os.environ.get("MATHVIZ_USER_DIR")
    if override:
        return Path(override)
    if IS_FROZEN:
        if sys.platform == "win32":
            base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        else:
            base = str(Path.home())
        return Path(base) / "MathViz"
    return Path(__file__).resolve().parents[2]


DATA_DIR = _data_dir()

# 版本号：安装包（packaging/installer.iss 的 MyAppVersion）与反馈码里的记录都用它，
# 改版本时两处一起改，否则你收到的反馈会写着旧版本号。
APP_VERSION = "1.3.0"

# .env 可能两份都有（开发时同源、打包后用户目录优先），逐个找
ENV_FILE = DATA_DIR / ".env"
ENV_FILE_FALLBACK = APP_DIR / ".env"

ICON_FILE = APP_DIR / "assets" / "mathviz-icon-v2.ico"
# 内置示例课件：开发时是项目里的 samples/，打包后由 MathViz.spec 的 datas
# 放进 _internal/samples/（APP_DIR 在两种形态下都指向"资源根"，所以路径一致）。
SAMPLES_DIR = APP_DIR / "samples"
SCENES_DIR = DATA_DIR / "scenes"
OUTPUT_MEDIA_DIR = DATA_DIR / "media"                # 成片归档（用户目录）


def default_work_dir() -> Path:
    """渲染工作目录：必须无空格、无中文（LaTeX 在带空格路径下会闹脾气）。

    优先级：环境变量 MATHVIZ_WORK_DIR > 系统本地目录 > 临时目录。
    Windows 用 %LOCALAPPDATA%（形如 C:\\Users\\xxx\\AppData\\Local，天然无空格）。
    """
    override = os.environ.get("MATHVIZ_WORK_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "MathVizWork"
    return Path(tempfile.gettempdir()) / "MathVizWork"


# 渲染工作目录（渲染时的 cwd 与中间产物，不入库）
RENDER_WORK_DIR = default_work_dir()
RENDER_MEDIA_DIR = RENDER_WORK_DIR / "media"

# ── 模型供应商 ────────────────────────────────────────────────────────
# 旧名字保留，兼容尚在引用它们的脚本；实际取值请用 base_url() / model()。
DEEPSEEK_BASE_URL = providers.get("deepseek").base_url
DEEPSEEK_MODEL = providers.get("deepseek").model

# 用户选定的供应商 id（界面写、环境变量可覆盖）
PROVIDER_FILE = DATA_DIR / "llm.json"
PROVIDER_ENV_KEY = "MATHVIZ_PROVIDER"

# 指向"真正存放 Key 的环境变量名"的间接配置键（写在 .env 中）
API_KEY_ENV_NAME_KEY = "MATHVIZ_API_KEY_ENV_NAME"
LEGACY_API_KEY_ENV_NAME_KEY = "DEEPSEEK_API_KEY_ENV_NAME"

# 默认查找的环境变量名（旧接口，等价于当前供应商的 key_env_names）
DEFAULT_API_KEY_VAR_NAMES = providers.get("deepseek").key_env_names

# 端点 / 模型 / token 上限的手动覆盖键
BASE_URL_ENV_KEY = "MATHVIZ_BASE_URL"
MODEL_ENV_KEY = "MATHVIZ_MODEL"
CODE_MAX_TOKENS_ENV_KEY = "MATHVIZ_CODE_MAX_TOKENS"


def _provider_settings() -> dict:
    """读 llm.json（界面写入的供应商选择与各家的端点覆盖）。坏了就当没配过。"""
    try:
        data = json.loads(PROVIDER_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _overrides() -> dict:
    """llm.json 的 overrides：{供应商 id: {base_url/model: 用户填的值}}。"""
    data = _provider_settings().get("overrides")
    return data if isinstance(data, dict) else {}


def _override_for(provider_id: str, field: str) -> str:
    """某家供应商自己填的端点/模型；没填返回空串。

    覆写项必须按供应商 id 分键。以前所有档共用一个 `base_url` 键，切到别家
    就会把上一家的地址带过去（表现为 401 或悄悄调错家），而界面层却又做了
    归属校验 —— 两边规则不一致，迟早出事。
    """
    entry = _overrides().get(provider_id)
    if isinstance(entry, dict):
        val = entry.get(field)
        if isinstance(val, str) and val.strip():
            return val.strip()
    # 早期版本把自定义档的两个值写在顶层，老配置要继续能读
    if provider_id == "custom":
        legacy = _provider_settings().get(f"custom_{field}")
        if isinstance(legacy, str) and legacy.strip():
            return legacy.strip()
    return ""


def provider_override(provider_id: str, field: str) -> str:
    """给界面读某家供应商的端点/模型覆盖（未填返回空）。"""
    return _override_for(provider_id, field)


def current_provider_id() -> str:
    """当前供应商 id：环境变量 > llm.json > 默认。未知值会被 providers.get 兜住。"""
    raw = (os.environ.get(PROVIDER_ENV_KEY)
           or _provider_settings().get("provider")
           or providers.DEFAULT_PROVIDER_ID)
    return str(raw).strip().lower()


def current_provider() -> providers.Provider:
    return providers.get(current_provider_id())


def provider_label() -> str:
    return current_provider().label


def save_provider(provider_id: str,
                  base_url: str | None = None, model: str | None = None) -> Path:
    """记住用户选的供应商，以及**这家自己的**端点/模型覆盖。

    覆盖项按 pid 分开存，切供应商互不串台。参数区分两种"空"：
      - `None`（不传）= 这项不碰，单纯切供应商时不会抹掉已存的覆盖；
      - `""`（显式空串）= 恢复档案默认，删掉该项。
    传档案默认值也视为恢复默认，界面预填默认值直接保存不会把档案锁死。
    """
    pid = providers.get(provider_id).id          # 先规范化，非法 id 落回默认
    p = providers.PROVIDERS[pid]
    settings = _provider_settings()
    settings["provider"] = pid

    overrides = settings.get("overrides")
    if not isinstance(overrides, dict):
        overrides = {}
    entry = overrides.get(pid)
    if not isinstance(entry, dict):
        entry = {}
    for field, value in (("base_url", base_url), ("model", model)):
        if value is None:
            continue                      # 没提这项，原样保留
        v = value.strip()
        if v and v != getattr(p, field, ""):
            entry[field] = v
        else:
            entry.pop(field, None)
    if entry:
        overrides[pid] = entry
    else:
        overrides.pop(pid, None)
    settings["overrides"] = overrides

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PROVIDER_FILE.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return PROVIDER_FILE


def _setting_or_env(env_key: str, json_key: str, fallback: str = "") -> str:
    """环境变量 > llm.json > 档案默认值。环境变量优先，方便临时试一家新模型。"""
    val = os.environ.get(env_key)
    if val and val.strip():
        return val.strip()
    val = _provider_settings().get(json_key)
    if isinstance(val, str) and val.strip():
        return val.strip()
    return fallback


def base_url() -> str:
    """OpenAI 兼容端点：环境变量 > 这家自己的覆盖 > 档案默认。

    绝不读全局 `base_url` 键 —— 那会让切供应商后仍用上一家的端点。
    """
    p = current_provider()
    env = os.environ.get(BASE_URL_ENV_KEY)
    if env and env.strip():
        return env.strip()
    return _override_for(p.id, "base_url") or p.base_url


def model() -> str:
    p = current_provider()
    env = os.environ.get(MODEL_ENV_KEY)
    if env and env.strip():
        return env.strip()
    return _override_for(p.id, "model") or p.model


def code_max_tokens() -> int:
    """脚本类输出的 token 上限。必须随供应商走 —— 用别家上限跑 DeepSeek 的
    8192 会白烧额度，反过来会把脚本腰斩成 `'(' was never closed`。"""
    raw = _setting_or_env(CODE_MAX_TOKENS_ENV_KEY, "code_max_tokens", "")
    if raw:
        try:
            val = int(raw)
            if val >= 512:
                return val
        except ValueError:
            pass
    return current_provider().code_max_tokens


def requires_api_key() -> bool:
    return current_provider().requires_key


def _var_names_for(p: providers.Provider) -> tuple[str, ...]:
    """某家供应商该找哪些环境变量名。规则见 api_key_var_names 的注释。"""
    env_file = load_env_file()
    extra = (os.environ.get(API_KEY_ENV_NAME_KEY)
             or env_file.get(API_KEY_ENV_NAME_KEY) or "")
    if p.id == "deepseek":
        legacy = (os.environ.get(LEGACY_API_KEY_ENV_NAME_KEY)
                  or env_file.get(LEGACY_API_KEY_ENV_NAME_KEY) or "")
        if legacy:
            extra = f"{extra} {legacy}".strip()
    names: list[str] = []
    if extra:
        for n in extra.replace(",", " ").split():
            if n and n not in names:
                names.append(n)
    for n in p.key_env_names:
        if n not in names:
            names.append(n)
    return tuple(names)


def api_key_var_names() -> tuple[str, ...]:
    """自定义变量名（来自 .env 或环境变量）优先，其后是当前供应商的默认名。

    注意两个自定义键的区别（这里踩过）：

    - `MATHVIZ_API_KEY_ENV_NAME`：通用覆盖，用户明确表示"当前这家的 Key 放在
      这个怪名字的环境变量里"，对所有供应商生效。
    - `DEEPSEEK_API_KEY_ENV_NAME`：**只对 DeepSeek 生效**。这是 1.1.0 时代就
      存在的键，很多人的 .env 里写着它（如 `Deepseek_apikey_ChRis1`）。如果新
      引入的多供应商也去读它，切到 Moonshot 时会顺着这个变量把 DeepSeek 的
      Key 摸出来，表现为"配的是别家却一直用 DeepSeek 的额度"，或者干脆 401。
      老配置要能用，但不能越界。
    """
    return _var_names_for(current_provider())

# 课件文本过长时截断，避免 token 爆炸
MAX_COURSETEXT_CHARS = 60000

# 课件文件大小门槛（AI 上下文有限：超大文件通常意味着整本书而非一节课，
# 即便文本截断，解析耗时和提取质量也会崩坏，不如一开始就拒收并提示拆分）
MAX_FILE_SIZE_MB = 20

# ── 大文件的"体脂率"判定 ───────────────────────────────────────────────
# PPT/DOCX 常因为高清图片、视频而虚胖到几百 MB，但文本可能只有几 KB。
# 这类文件的媒体部分在解析时是被惰性跳过的（实测 448MB PPT 提取文本仅 2.3s），
# 若按总大小一刀切会误杀大量正常课件。因此：
#   ① 用 zip 目录表算出"媒体 vs 文本"的体脂率（不读内容，毫秒级）
#   ② 只有"文本部分"本身超限才拒收，媒体再大也放行
MAX_CONTENT_TEXT_MB = 8      # 结构化文档里非媒体部分的体积上限
MAX_FILE_SIZE_MB_HARD = 1024  # 绝对上限（1 GB），超过一律拒收，防病态文件

# 支持的课件格式（与界面提示、文件对话框保持一致）
COURSE_EXTENSIONS = (".pdf", ".pptx", ".docx", ".md", ".txt", ".tex")


def _strip_inline_comment(val: str) -> str:
    """去掉行尾注释：`sk-xxx  # 我的 key` -> `sk-xxx`。

    只认"引号外、且 # 前面有空白"的注释 —— 否则值里本来带的 # （密码常见）
    会被误当注释砍掉。手工编辑 .env 加注是再自然不过的动作，原来会把整段注释
    连进 Key 里，界面显示"已配置"但请求一律 401，用户根本查不出来。
    """
    out: list[str] = []
    quote = ""
    for i, ch in enumerate(val):
        if quote:
            out.append(ch)
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or val[i - 1] in " \t"):
            break
        else:
            out.append(ch)
    return "".join(out).strip()


def load_env_file() -> dict:
    """极简 .env 解析，不引入额外依赖。

    用户目录那份优先（打包后程序目录可能是只读的，Key 只能写在用户目录）；
    两份同名键以先读到的为准。
    """
    result = {}
    for path in (ENV_FILE, ENV_FILE_FALLBACK):
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            val = _strip_inline_comment(val)
            result.setdefault(key.strip(), val.strip('"').strip("'"))
    return result


def save_api_key(key: str, provider_id: str | None = None) -> Path:
    """把 Key 写进用户目录的 .env（首次启动向导 / 设置里改 Key 用）。

    打过包之后没有项目根目录可写，也没法替用户设环境变量，只能落到
    %LOCALAPPDATA%\\MathViz\\.env —— 那里不入库、不随卸载残留到别人的机器上。

    只覆盖**这家供应商**那一行：各家的 Key 分变量名存放，换回 DeepSeek 时
    原来的 Key 还在。以前写死 `DEEPSEEK_API_KEY=` 一行，换家就会把上一家的
    Key 抹掉。
    """
    p = providers.get(provider_id) if provider_id else current_provider()
    var = p.key_env_names[0]
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if ENV_FILE.exists():
        lines = ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines()
    kept = [ln for ln in lines
            if not ln.strip().startswith(f"{var}=")]
    kept.append(f"{var}={key.strip()}")
    ENV_FILE.write_text("\n".join(kept) + "\n", encoding="utf-8")
    return ENV_FILE


def get_api_key(provider_id: str | None = None) -> str | None:
    p = providers.get(provider_id) if provider_id else current_provider()
    names = _var_names_for(p)
    env_file = load_env_file()
    for name in names:
        val = os.environ.get(name)
        if val and val.strip():
            return val.strip()
    for name in names:
        val = env_file.get(name)
        if val and val.strip():
            return val.strip()
    return None


def api_key_source() -> str:
    """返回 Key 的来源描述，用于界面显示。"""
    env_file = load_env_file()
    for name in api_key_var_names():
        if os.environ.get(name, "").strip():
            return f"环境变量 {name}"
    for name in api_key_var_names():
        if env_file.get(name, "").strip():
            return f".env 文件（{name}）"
    return "未找到"


def ensure_dirs():
    # 缓存目录在这里一并建好（不 import cache 模块，避免循环依赖）
    cache_dir = DATA_DIR / "cache"
    for d in (SCENES_DIR, OUTPUT_MEDIA_DIR, RENDER_WORK_DIR, RENDER_MEDIA_DIR,
              cache_dir):
        d.mkdir(parents=True, exist_ok=True)
