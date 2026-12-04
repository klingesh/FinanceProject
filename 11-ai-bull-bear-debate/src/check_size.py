"""Size of the folder that will be published (local-only paths from .gitignore left out).

Limits: no file above 20 MB, the whole folder at most about 60 MB. Writes outputs/published_size.csv.
"""
from __future__ import annotations

import fnmatch
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import OUTPUTS_DIR, PROJECT_DIR  # noqa: E402

FILE_LIMIT_MB, FOLDER_LIMIT_MB = 20.0, 60.0


def ignore_patterns() -> list[str]:
    """Patterns from .gitignore (simple globs and folder names)."""
    lines = (PROJECT_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]


def is_ignored(rel: str, pats: list[str]) -> bool:
    """True if a project-relative posix path matches a .gitignore pattern."""
    parts = rel.split("/")
    for p in pats:
        if p.endswith("/"):
            d = p.rstrip("/")
            if "/" in d:
                if rel.startswith(d + "/"):
                    return True
            elif d in parts[:-1]:
                return True
        elif fnmatch.fnmatch(parts[-1], p) or fnmatch.fnmatch(rel, p):
            return True
    return False


def published_size() -> tuple[float, pd.DataFrame]:
    """Total size in MB and a table of the published files."""
    pats = ignore_patterns()
    rows = []
    for f in PROJECT_DIR.rglob("*"):
        if f.is_file():
            rel = f.relative_to(PROJECT_DIR).as_posix()
            if not is_ignored(rel, pats):
                rows.append({"file": rel, "mb": f.stat().st_size / 1e6})
    df = pd.DataFrame(rows).sort_values("mb", ascending=False)
    return float(df["mb"].sum()), df


if __name__ == "__main__":
    total, df = published_size()
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUTPUTS_DIR / "published_size.csv", index=False, float_format="%.4f")
    big = df[df["mb"] > FILE_LIMIT_MB]
    print(f"published: {len(df)} files, {total:.2f} MB; largest {df['file'].iloc[0]} {df['mb'].iloc[0]:.2f} MB; "
          f"files over {FILE_LIMIT_MB:.0f} MB: {len(big)}; folder limit {'OK' if total <= FOLDER_LIMIT_MB else 'EXCEEDED'}")
