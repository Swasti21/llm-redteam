"""LLM providers behind one interface."""
from config import Settings

from .base import LLMProvider, Message, ResilientProvider


def get_provider(settings: Settings, judge: bool = False) -> ResilientProvider:
    """Build the provider chosen in .env, wrapped with rate limiting and retries."""
    name = (settings.judge_provider or settings.llm_provider) if judge else settings.llm_provider
    model = settings.model_name(judge)
    if name == "mock":
        from .mock import MockJudge, MockProvider

        inner: LLMProvider = MockJudge() if judge else MockProvider()
    elif name == "gemini":
        from .gemini import GeminiProvider

        inner = GeminiProvider(settings.gemini_api_key, model, settings.temperature)
    else:
        from .ollama import OllamaProvider

        inner = OllamaProvider(settings.ollama_host, model, settings.temperature)
    rpm = 0 if name == "mock" else settings.requests_per_minute
    return ResilientProvider(inner, rpm, settings.max_retries)


__all__ = ["LLMProvider", "Message", "ResilientProvider", "get_provider"]
