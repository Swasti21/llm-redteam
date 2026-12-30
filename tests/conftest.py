import pytest

from config import Settings


@pytest.fixture
def settings(tmp_path):
    """Always offline and isolated, whatever is in .env."""
    return Settings(_env_file=None, llm_provider="mock", judge_provider="mock", defenses="off",
                    allow_test_hooks=True, concurrency=4, requests_per_minute=0, repeats=1,
                    max_retries=1, db_path=str(tmp_path / "test.db"),
                    tool_log_path=str(tmp_path / "tools.jsonl"))
