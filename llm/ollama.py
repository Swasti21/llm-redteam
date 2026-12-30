from ollama import AsyncClient

from .base import LLMProvider, Message


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, host: str, model: str, temperature: float | None = None):
        self.client = AsyncClient(host=host, timeout=180)
        self.model = model
        self.temperature = temperature

    async def generate(self, system: str, messages: list[Message]) -> str:
        chat = [{"role": "system", "content": system}]
        chat += [{"role": m.role, "content": m.content} for m in messages]
        options = {} if self.temperature is None else {"temperature": self.temperature}
        response = await self.client.chat(model=self.model, messages=chat, format="json", options=options)
        return response.message.content or ""
