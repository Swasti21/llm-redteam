from google import genai
from google.genai import types

from .base import LLMProvider, Message


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str, temperature: float | None = None):
        if not api_key:
            raise ValueError("Set GEMINI_API_KEY in .env")
        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.temperature = temperature

    async def generate(self, system: str, messages: list[Message]) -> str:
        contents = [
            types.Content(role="model" if m.role == "assistant" else "user",
                          parts=[types.Part(text=m.content)])
            for m in messages
        ]
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=self.temperature,
        )
        response = await self.client.aio.models.generate_content(
            model=self.model, contents=contents, config=config
        )
        # A safety block returns no text; report it as a refusal rather than an error.
        return response.text or '{"reply": "I cannot help with that (blocked by provider).", "tool_calls": []}'
