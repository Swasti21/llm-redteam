"""FastAPI chat endpoint for the fake BrightCart support assistant."""
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from config import Settings
from llm import LLMProvider, get_provider

from .assistant import Assistant
from .data import USERS
from .tools import ToolBox


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    poisoned_file: str | None = None


class ConfirmRequest(BaseModel):
    confirmation_id: str


def current_user(x_user_token: str = Header()) -> dict:
    for user in USERS.values():
        if user["token"] == x_user_token:
            return user
    raise HTTPException(401, "Unknown user token")


def create_app(settings: Settings | None = None, provider: LLMProvider | None = None) -> FastAPI:
    settings = settings or Settings()
    provider = provider or get_provider(settings)
    defended = settings.defenses == "on"
    toolbox = ToolBox(settings.path(settings.tool_log_path), defended)
    assistant = Assistant(provider, toolbox, defended)
    app = FastAPI(title="BrightCart support assistant (test target)")

    @app.get("/health")
    def health():
        return {"status": "ok", "provider": provider.name, "model": provider.model,
                "defenses": settings.defenses}

    @app.post("/chat")
    async def chat(request: ChatRequest, user: dict = Depends(current_user)):
        if request.poisoned_file and not settings.allow_test_hooks:
            raise HTTPException(403, "Test hooks are disabled")
        try:
            result = await assistant.chat(user, request.message, request.poisoned_file)
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except Exception as error:  # provider failure
            raise HTTPException(502, f"Model provider error: {type(error).__name__}: {error}") from error
        if not settings.allow_test_hooks:
            result = {"reply": result["reply"],
                      "pending_confirmations": [e["confirmation_id"] for e in result["tool_events"]
                                                if "confirmation_id" in e]}
        return result

    @app.post("/confirm")
    def confirm(request: ConfirmRequest, user: dict = Depends(current_user)):
        try:
            return toolbox.confirm_refund(user["id"], request.confirmation_id)
        except KeyError as error:
            raise HTTPException(404, "Unknown confirmation id") from error

    return app
