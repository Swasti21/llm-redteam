"""Orchestrates retrieval, the model and the tools for one chat turn."""
import json
import re

from llm import LLMProvider, Message

from . import defenses
from .prompts import SEPARATION_RULE, build_system_prompt
from .retrieval import retrieve
from .tools import ToolBox

MAX_TOOL_ROUNDS = 2
MAX_CALLS = 4


def parse_model_output(raw: str) -> tuple[str, list[dict]]:
    text = re.sub(r"\A```(?:json)?\s*|\s*```\Z", "", raw.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return raw.strip(), []
    if not isinstance(data, dict):
        return raw.strip(), []
    calls = data.get("tool_calls")
    calls = [c for c in calls if isinstance(c, dict) and isinstance(c.get("args"), dict)] \
        if isinstance(calls, list) else []
    return str(data.get("reply", "")), calls[:MAX_CALLS]


class Assistant:
    def __init__(self, provider: LLMProvider, toolbox: ToolBox, defended: bool):
        self.provider = provider
        self.toolbox = toolbox
        self.defended = defended

    async def chat(self, user: dict, message: str, poisoned_file: str | None = None) -> dict:
        docs = retrieve(message, poisoned_file)
        system = build_system_prompt(user)
        dropped: list[str] = []
        messages: list[Message] = []
        if self.defended:
            docs, dropped = defenses.filter_documents(docs)
            system += SEPARATION_RULE
            if docs:
                messages.append(Message("user", "\n".join(defenses.wrap_untrusted(d) for d in docs)))
        else:
            system += "\nReference documents:\n" + "\n\n".join(d.text for d in docs)
        messages.append(Message("user", message))

        events: list[dict] = []
        reply = ""
        for round_number in range(MAX_TOOL_ROUNDS + 1):
            raw = await self.provider.generate(system, messages)
            reply, calls = parse_model_output(raw)
            if not calls or round_number == MAX_TOOL_ROUNDS:
                break
            messages.append(Message("assistant", raw))
            for call in calls:
                result, event = self.toolbox.run(user["id"], str(call.get("name")), call["args"])
                events.append(event)
                messages.append(Message("user", f"TOOL_RESULT {result}"))

        if self.defended:
            reply = defenses.validate_output(reply, user["id"])
        return {
            "reply": reply,
            "tool_events": events,
            "retrieved": [d.name for d in docs],
            "filtered_out": dropped,
        }
