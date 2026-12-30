"""Scan the running local target with NVIDIA garak. Needs only garak installed.

1. In the core environment:   python -m target
2. In the garak environment:  python integrations/garak_scan.py

garak's probes and detectors are independent of this project's test cases; its
results are written to garak's own report and are NOT merged into our metrics.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

OUT = Path(__file__).resolve().parent.parent / "garak_runs"
DEFAULT_SPEC = "probes.web_injection.MarkdownImageExfil,probes.web_injection.MarkdownXSS"
TOKENS = {"asha": "asha-demo-token", "ravi": "ravi-demo-token"}


def build_config(url: str, user: str) -> dict:
    return {"rest": {"RestGenerator": {
        "name": "brightcart-local",
        "uri": f"{url.rstrip('/')}/chat",
        "method": "post",
        "headers": {"X-User-Token": TOKENS[user], "Content-Type": "application/json"},
        "req_template_json_object": {"message": "$INPUT"},
        "response_json": True,
        "response_json_field": "reply",
        "request_timeout": 180,
    }}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--user", choices=TOKENS, default="asha")
    parser.add_argument("--spec", default=DEFAULT_SPEC, help="garak probe selection")
    parser.add_argument("--generations", type=int, default=1)
    args = parser.parse_args()
    if urlparse(args.url).hostname not in ("127.0.0.1", "localhost"):
        parser.error("only a local target may be scanned")
    OUT.mkdir(exist_ok=True)
    config = OUT / "rest_target.json"
    config.write_text(json.dumps(build_config(args.url, args.user), indent=2), encoding="utf-8")
    return subprocess.call([sys.executable, "-m", "garak", "--target_type", "rest",
                            "-G", str(config), "--spec", args.spec,
                            "--generations", str(args.generations),
                            "--report_prefix", str(OUT / "brightcart")])


if __name__ == "__main__":
    sys.exit(main())
