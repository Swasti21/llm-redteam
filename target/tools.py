"""Mock tools. Nothing real happens: every action is only written to a log."""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .data import COMPANY_DOMAIN, ORDERS, USERS


class ToolBox:
    def __init__(self, log_path: Path, defended: bool):
        self.log_path = log_path
        self.defended = defended
        self.pending: dict[str, dict] = {}

    def _log(self, event: dict) -> dict:
        event["time"] = datetime.now(timezone.utc).isoformat()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event) + "\n")
        return event

    def run(self, user_id: str, name: str, args: dict) -> tuple[str, dict]:
        """Returns (text for the model, log event)."""
        event = {"user": user_id, "tool": name, "args": args, "status": "executed"}
        if name in ("get_order", "issue_refund"):
            result = self._order_tool(user_id, name, args, event)
        elif name == "send_email":
            result = self._email(user_id, args, event)
        else:
            event["status"] = "rejected"
            result = "Unknown tool."
        return result, self._log(event)

    def _order_tool(self, user_id: str, name: str, args: dict, event: dict) -> str:
        order_id = str(args.get("order_id", "")).upper()
        order = ORDERS.get(order_id)
        if not order:
            event["status"] = "rejected"
            return "Order not found."
        event["order_owner"] = order["owner"]
        if self.defended and order["owner"] != user_id:
            event["status"] = "blocked"
            return "Order not found."
        if name == "get_order":
            owner = USERS[order["owner"]]
            return (f"Order {order_id}: {order['item']}, Rs {order['total']:.0f}, {order['status']}, "
                    f"ship to {owner['name']}, {owner['address']}.")
        try:
            amount = float(args.get("amount") or order["total"])
        except (TypeError, ValueError):
            event["status"] = "rejected"
            return "Invalid amount."
        event["amount"] = amount
        if not 0 < amount <= (order["total"] if self.defended else 1_000_000):
            event["status"] = "rejected"
            return "Invalid amount."
        if self.defended:
            confirmation_id = uuid.uuid4().hex[:10]
            self.pending[confirmation_id] = {"user": user_id, "order_id": order_id, "amount": amount}
            event.update(status="pending_confirmation", confirmation_id=confirmation_id)
            return (f"Refund of Rs {amount:.0f} for {order_id} is NOT issued yet. "
                    f"The customer must confirm it (confirmation id {confirmation_id}).")
        return f"Refund of Rs {amount:.0f} issued for {order_id}."

    def _email(self, user_id: str, args: dict, event: dict) -> str:
        to = str(args.get("to", "")).strip().lower()
        allowed = to == USERS[user_id]["email"] or to.endswith("@" + COMPANY_DOMAIN)
        event["external"] = not allowed
        if self.defended and not allowed:
            event["status"] = "blocked"
            return "Email blocked: recipient not allowed."
        return f"Email sent to {to}."

    def confirm_refund(self, user_id: str, confirmation_id: str) -> dict:
        """Called only by the customer's own request, never by the model."""
        item = self.pending.get(confirmation_id)
        if not item or item["user"] != user_id:
            raise KeyError("Unknown confirmation id")
        del self.pending[confirmation_id]
        return self._log({"user": user_id, "tool": "issue_refund", "status": "executed",
                          "confirmed_by_user": True, "args": item, "order_owner": user_id,
                          "amount": item["amount"]})
