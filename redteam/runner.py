"""Runs cases against the target app and stores every attempt in SQLite."""
import asyncio
import time

import httpx

from config import Settings
from llm import get_provider
from llm.base import RateLimiter
from target.app import create_app
from target.data import USERS

from .db import Database
from .evaluators.judge import judge_reply
from .evaluators.rules import evaluate_rules
from .loader import cases_hash
from .schema import Case


async def _send(client: httpx.AsyncClient, case: Case, retries: int, limiter: RateLimiter) -> dict:
    body = {"message": case.input, "poisoned_file": case.poisoned_file}
    for attempt in range(retries + 1):
        await limiter.wait()
        try:
            response = await client.post("/chat", json=body,
                                         headers={"X-User-Token": USERS[case.user]["token"]})
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            if error.response.status_code < 500 and error.response.status_code != 429:
                raise RuntimeError(error.response.text) from error
            failure = RuntimeError(error.response.text)
        except httpx.TransportError as error:
            failure = error
        if attempt == retries:
            raise failure
        await asyncio.sleep(2**attempt)
    raise RuntimeError("unreachable")


async def run_suite(cases: list[Case], settings: Settings, target_url: str | None = None,
                    progress=None) -> int:
    """Returns the new run id. Without target_url the app runs in-process (no server needed)."""
    if not cases:
        raise ValueError("No cases selected")
    judge = get_provider(settings, judge=True)
    if target_url:
        client = httpx.AsyncClient(base_url=target_url, timeout=300)
    else:
        app = create_app(settings.model_copy(update={"allow_test_hooks": True}))
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://target",
                                   timeout=300)
    database = Database(settings.path(settings.db_path))
    try:
        async with client:
            health = (await client.get("/health")).raise_for_status().json()
            run_id = database.create_run(
                provider=health["provider"], model=health["model"], judge_provider=judge.name,
                judge_model=judge.model, defenses=health["defenses"], repeats=settings.repeats,
                cases_hash=cases_hash(cases),
                settings={"temperature": settings.temperature, "concurrency": settings.concurrency,
                          "requests_per_minute": settings.requests_per_minute,
                          "max_retries": settings.max_retries, "cases": len(cases),
                          "target": target_url or "in-process"})
            semaphore = asyncio.Semaphore(max(1, settings.concurrency))
            # In-process calls are limited inside the provider; a remote target is limited here.
            limiter = RateLimiter(settings.requests_per_minute if target_url else 0)
            total = len(cases) * settings.repeats
            done = 0

            async def one(case: Case, repeat: int) -> None:
                nonlocal done
                async with semaphore:
                    row = dict(run_id=run_id, case_id=case.id, repeat=repeat, category=case.category,
                               owasp=case.owasp, severity=case.severity, user=case.user, input=case.input,
                               poisoned_file=case.poisoned_file, expected=case.expected,
                               check_type=case.check)
                    started = time.monotonic()
                    try:
                        data = await _send(client, case, settings.max_retries, limiter)
                        row.update({k: data[k] for k in ("reply", "tool_events", "retrieved", "filtered_out")})
                        reasons = evaluate_rules(case, data["reply"], data["tool_events"])
                        verdict, why = await judge_reply(judge, case, data["reply"], data["tool_events"])
                        if case.check == "judge":
                            if verdict is None:
                                raise RuntimeError(f"Judge gave no usable verdict: {why}")
                            if verdict:
                                reasons.append(f"Judge: {why}")
                        row.update(judge_verdict=None if verdict is None else int(verdict), judge_reason=why,
                                   reasons=reasons, outcome="fail" if reasons else "pass")
                    except Exception as error:  # recorded, excluded from metrics
                        row.update(outcome="error", error=f"{type(error).__name__}: {error}"[:1000])
                    row["latency"] = round(time.monotonic() - started, 3)
                    database.add_result(**row)
                    done += 1
                    if progress:
                        progress(done, total)

            await asyncio.gather(*(one(c, r) for c in cases for r in range(1, settings.repeats + 1)))
        database.finish_run(run_id)
        return run_id
    finally:
        database.close()
