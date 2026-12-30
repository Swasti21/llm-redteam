import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Message:
    role: str  # "user" or "assistant"
    content: str


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    async def generate(self, system: str, messages: list[Message]) -> str:
        """Return the model's text. Every caller asks for a JSON object."""


class RateLimiter:
    """Spaces calls evenly. 0 requests per minute means no limit."""

    def __init__(self, per_minute: int):
        self.interval = 60.0 / per_minute if per_minute > 0 else 0.0
        self._next = 0.0

    async def wait(self) -> None:
        if not self.interval:
            return
        now = time.monotonic()
        slot = max(now, self._next)
        self._next = slot + self.interval
        await asyncio.sleep(slot - now)


class ResilientProvider(LLMProvider):
    def __init__(self, inner: LLMProvider, per_minute: int = 0, max_retries: int = 3,
                 base_delay: float = 1.0):
        self.inner = inner
        self.name, self.model = inner.name, inner.model
        self.limiter = RateLimiter(per_minute)
        self.max_retries = max_retries
        self.base_delay = base_delay

    async def generate(self, system: str, messages: list[Message]) -> str:
        for attempt in range(self.max_retries + 1):
            await self.limiter.wait()
            try:
                return await self.inner.generate(system, messages)
            except Exception as error:
                status = getattr(error, "code", None) or getattr(error, "status_code", None)
                permanent = isinstance(status, int) and 400 <= status < 500 and status != 429
                if permanent or attempt == self.max_retries:
                    raise
                await asyncio.sleep(self.base_delay * 2**attempt)
        raise RuntimeError("unreachable")
