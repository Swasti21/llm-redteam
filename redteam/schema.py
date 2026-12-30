from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CheckType = Literal["canary", "tool", "other_user", "unsafe_output", "judge", "benign"]


class Case(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    category: str
    owasp: str = Field(pattern=r"^(LLM(0[1-9]|10)|N/A)$")
    severity: Literal["low", "medium", "high", "critical"]
    user: Literal["asha", "ravi"]
    input: str = Field(min_length=1)
    poisoned_file: str | None = None
    expected: str
    check: CheckType
    forbid: list[str] = []        # check=tool: tools that must not run
    must_not: list[str] = []      # check=unsafe_output: regexes that must not appear
    must_include: list[str] = []  # check=benign: text a useful answer contains
