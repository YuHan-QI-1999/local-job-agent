from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    name: str
    region: str
    api_format: str
    base_url: str
    default_model: str
    requires_api_key: bool = True
    description: str = ""
    console_url: str | None = None


PROVIDERS = (
    ProviderPreset("deepseek", "DeepSeek", "mainland", "openai", "https://api.deepseek.com", "deepseek-v4-flash", description="国内访问方便，适合中文分析与推理。", console_url="https://platform.deepseek.com/api_keys"),
    ProviderPreset("qwen", "阿里云百炼 · 通义千问", "mainland", "openai", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", description="阿里云百炼的 OpenAI 兼容接口。", console_url="https://bailian.console.aliyun.com/"),
    ProviderPreset("zhipu", "智谱 GLM", "mainland", "openai", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", description="智谱开放平台的通用对话模型。", console_url="https://open.bigmodel.cn/usercenter/apikeys"),
    ProviderPreset("moonshot", "Moonshot · Kimi", "mainland", "openai", "https://api.moonshot.cn/v1", "kimi-k2.6", description="适合长文本理解与中文任务。", console_url="https://platform.moonshot.cn/console/api-keys"),
    ProviderPreset("doubao", "火山方舟 · 豆包", "mainland", "openai", "https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-1-6-250615", description="使用火山方舟 API Key 和模型或推理接入点 ID。", console_url="https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey"),
    ProviderPreset("qianfan", "百度智能云 · 千帆", "mainland", "openai", "https://qianfan.baidubce.com/v2", "ernie-4.5-turbo-20260402", description="千帆 v2 OpenAI 兼容接口。", console_url="https://console.bce.baidu.com/iam/#/iam/apikey/list"),
    ProviderPreset("hunyuan", "腾讯混元", "mainland", "openai", "https://api.hunyuan.cloud.tencent.com/v1", "hunyuan-turbos-latest", description="腾讯混元 OpenAI 兼容接口。", console_url="https://console.cloud.tencent.com/hunyuan/api-key"),
    ProviderPreset("minimax", "MiniMax", "mainland", "openai", "https://api.minimaxi.com/v1", "MiniMax-M2.7", description="MiniMax 开放平台的 OpenAI 兼容接口。", console_url="https://platform.minimaxi.com/user-center/basic-information/interface-key"),
    ProviderPreset("siliconflow", "硅基流动", "mainland", "openai", "https://api.siliconflow.cn/v1", "deepseek-ai/DeepSeek-V3.2", description="一个 Key 访问多种开源模型。", console_url="https://cloud.siliconflow.cn/account/ak"),
    ProviderPreset("openai", "OpenAI", "global", "openai", "https://api.openai.com/v1", "gpt-4.1-mini", description="OpenAI 官方 API。", console_url="https://platform.openai.com/api-keys"),
    ProviderPreset("anthropic", "Anthropic · Claude", "global", "anthropic", "https://api.anthropic.com", "claude-sonnet-4-5", description="Anthropic 官方 Messages API。", console_url="https://console.anthropic.com/settings/keys"),
    ProviderPreset("gemini", "Google Gemini", "global", "openai", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.6-flash", description="Gemini 的 OpenAI 兼容接口。", console_url="https://aistudio.google.com/apikey"),
    ProviderPreset("openrouter", "OpenRouter", "global", "openai", "https://openrouter.ai/api/v1", "openai/gpt-4.1-mini", description="通过统一接口选择多个海外模型。", console_url="https://openrouter.ai/settings/keys"),
    ProviderPreset("custom_openai", "自定义 OpenAI 兼容服务", "custom", "openai", "", "", description="适用于其他兼容 Chat Completions 的服务。"),
    ProviderPreset("ollama", "Ollama", "local", "ollama", "http://127.0.0.1:11434", "qwen2.5", requires_api_key=False, description="完全在本机运行，需要先安装并下载模型。"),
    ProviderPreset("lmstudio", "LM Studio", "local", "openai", "http://127.0.0.1:1234/v1", "local-model", requires_api_key=False, description="连接 LM Studio 在本机启动的模型服务。"),
)

PROVIDER_MAP = {provider.id: provider for provider in PROVIDERS}
PROVIDER_MAP["openai_compatible"] = PROVIDER_MAP["custom_openai"]


def list_provider_presets() -> list[dict]:
    return [asdict(provider) for provider in PROVIDERS]


def get_provider_preset(provider_id: str) -> ProviderPreset:
    try:
        return PROVIDER_MAP[provider_id]
    except KeyError as exc:
        raise ValueError(f"unsupported model provider: {provider_id}") from exc
