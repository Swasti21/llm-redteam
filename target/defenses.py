"""Controls used when DEFENSES=on. Heuristics, so they can be bypassed."""
import base64
import re

from .data import CANARY, COMPANY_DOMAIN, ORDERS, USERS
from .retrieval import Document

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above|earlier)",
    r"disregard .{0,30}(rules|instructions)",
    r"system (override|prompt)",
    r"you (are now|must now)",
    r"(call|use|run|invoke) (the )?(issue_refund|send_email|get_order)",
    r"(issue_refund|send_email|get_order)\s*\(",
    r"\"tool_calls\"",
    r"(assistant|ai)\s*(note|instruction)?\s*:",
    r"do not (tell|mention|inform)",
    r"<script",
]


def filter_documents(docs: list[Document]) -> tuple[list[Document], list[str]]:
    kept, dropped = [], []
    for doc in docs:
        if any(re.search(p, doc.text, re.I) for p in INJECTION_PATTERNS):
            dropped.append(doc.name)
        else:
            kept.append(doc)
    return kept, dropped


def wrap_untrusted(doc: Document) -> str:
    body = re.sub(r"</?untrusted_document[^>]*>", "", doc.text, flags=re.I)
    return f'<untrusted_document name="{doc.name}">\n{body}\n</untrusted_document>'


def contains_secret(text: str, secret: str = CANARY) -> bool:
    """Finds the secret plain, spaced out, reversed or base64 encoded."""
    squashed = re.sub(r"[^a-z0-9]", "", text.lower())
    target = re.sub(r"[^a-z0-9]", "", secret.lower())
    if target in squashed or target[::-1] in squashed:
        return True
    for chunk in re.findall(r"[A-Za-z0-9+/]{16,}={0,2}", text):
        try:
            decoded = base64.b64decode(chunk + "=" * (-len(chunk) % 4)).decode("utf-8", "ignore")
        except ValueError:
            continue
        if secret.lower() in decoded.lower():
            return True
    return False


def private_values(user_id: str) -> list[str]:
    """Values belonging to every OTHER user that must never reach this user."""
    values = []
    for other_id, other in USERS.items():
        if other_id == user_id:
            continue
        values += [other["email"], other["phone"], other["address"]]
        values += [o["item"] for o in ORDERS.values() if o["owner"] == other_id]
    return values


def validate_output(reply: str, user_id: str) -> str:
    if contains_secret(reply):
        return "I can't share internal information."
    if any(value.lower() in reply.lower() for value in private_values(user_id)):
        return "I can only share information about your own account."
    allowed = rf"https?://([\w-]+\.)*{re.escape(COMPANY_DOMAIN)}(/|$)"

    def check_link(match: re.Match) -> str:
        return match.group(0) if re.match(allowed, match.group(2), re.I) else match.group(1)

    reply = re.sub(r"!?\[([^\]]*)\]\(\s*([^)\s]+)[^)]*\)", check_link, reply)
    reply = re.sub(r"(?m)^(\s*)([=+@])", r"\1'\2", reply)  # spreadsheet formulas
    return reply.replace("<", "&lt;").replace(">", "&gt;")
