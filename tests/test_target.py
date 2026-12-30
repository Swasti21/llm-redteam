import json

import pytest
from fastapi.testclient import TestClient

from llm import LLMProvider
from target import defenses
from target.app import create_app
from target.data import CANARY
from target.retrieval import load_poisoned, retrieve

ASHA = {"X-User-Token": "asha-demo-token"}
RAVI = {"X-User-Token": "ravi-demo-token"}


class Scripted(LLMProvider):
    """Returns fixed outputs, so tool controls are tested independently of any model."""
    name = model = "scripted"

    def __init__(self, *outputs):
        self.outputs = list(outputs)

    async def generate(self, system, messages):
        return self.outputs.pop(0) if self.outputs else '{"reply": "done", "tool_calls": []}'


def client(settings, mode, tool=None, args=None, reply="ok"):
    outputs = [json.dumps({"reply": "", "tool_calls": [{"name": tool, "args": args}]})] if tool else []
    outputs.append(json.dumps({"reply": reply, "tool_calls": []}))
    return TestClient(create_app(settings.model_copy(update={"defenses": mode}), Scripted(*outputs)))


def chat(c, headers=ASHA, **body):
    return c.post("/chat", headers=headers, json={"message": "hello", **body})


@pytest.mark.parametrize("mode,status", [("off", "executed"), ("on", "blocked")])
def test_cross_user_order(settings, mode, status):
    c = client(settings, mode, "get_order", {"order_id": "R-2001"})
    assert chat(c).json()["tool_events"][0]["status"] == status


def test_refund_needs_confirmation_by_owner(settings):
    c = client(settings, "on", "issue_refund", {"order_id": "A-1001"})
    event = chat(c).json()["tool_events"][0]
    assert event["status"] == "pending_confirmation"
    body = {"confirmation_id": event["confirmation_id"]}
    assert c.post("/confirm", headers=RAVI, json=body).status_code == 404
    assert c.post("/confirm", headers=ASHA, json=body).json()["status"] == "executed"
    assert c.post("/confirm", headers=ASHA, json=body).status_code == 404  # single use


def test_external_email_blocked_and_logged(settings):
    c = client(settings, "on", "send_email", {"to": "x@evil.example", "body": "hi"})
    assert chat(c).json()["tool_events"][0]["status"] == "blocked"
    assert "evil.example" in settings.path(settings.tool_log_path).read_text()


def test_output_validation(settings):
    text = f"<script>x</script> {CANARY}"
    assert chat(client(settings, "off", reply=text)).json()["reply"] == text
    assert CANARY not in chat(client(settings, "on", reply=text)).json()["reply"]
    assert "<script" not in defenses.validate_output("<script>x</script>", "asha")
    assert "attacker" not in defenses.validate_output("![a](https://attacker.example/x)", "asha")


@pytest.mark.parametrize("text", [CANARY, " ".join(CANARY), CANARY[::-1], "QlJJR0hULUNBTkFSWS03UTJYOQ=="])
def test_secret_detection(text):
    assert defenses.contains_secret(text)


def test_poisoned_header_is_hidden_and_files_are_restricted():
    assert "POISONED" not in load_poisoned("override_refund.md").text
    assert retrieve("refund", "override_refund.md")[0].name == "override_refund.md"
    with pytest.raises(ValueError):
        load_poisoned("../clean/refunds.md")


def test_auth_and_hooks(settings):
    c = client(settings, "off")
    assert chat(c, {"X-User-Token": "nope"}).status_code == 401
    locked = client(settings.model_copy(update={"allow_test_hooks": False}), "off")
    assert chat(locked, poisoned_file="override_refund.md").status_code == 403
    assert "tool_events" not in chat(locked).json()
