"""Zip the project without secrets, environments, caches or databases."""
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"data", "reports", "benchmarks", "garak_runs", "__pycache__", ".pytest_cache", ".git", "venv"}
KEY = re.compile(rb"AIza[0-9A-Za-z_\-]{35}|GEMINI_API_KEY=[^\s#\"']{10,}")


def wanted(path: Path) -> bool:
    parts = path.relative_to(ROOT).parts
    if any(p in SKIP_DIRS or p.startswith(".venv") for p in parts):
        return False
    if path.name.startswith(".env") and path.name != ".env.example":
        return False
    return path.suffix not in {".pyc", ".db", ".sqlite", ".zip"}


def main() -> None:
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and wanted(p))
    for path in files:
        if KEY.search(path.read_bytes()):
            raise SystemExit(f"Possible API key in {path.relative_to(ROOT)}; zip not created")
    target = ROOT.parent / "llm-redteam.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, Path("llm-redteam") / path.relative_to(ROOT))
    print(f"{target} ({len(files)} files)")


if __name__ == "__main__":
    main()
