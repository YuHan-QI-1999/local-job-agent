from __future__ import annotations

from pathlib import Path

from app.core.paths import ARTIFACTS_DIR, SNAPSHOTS_DIR, ensure_data_dirs


def write_text_artifact(artifact_id: str, text: str) -> tuple[str, str]:
    ensure_data_dirs()
    artifact_path = ARTIFACTS_DIR / f"{artifact_id}.txt"
    snapshot_path = SNAPSHOTS_DIR / f"{artifact_id}.txt"
    artifact_path.write_text(text, encoding="utf-8")
    snapshot_path.write_text(text, encoding="utf-8")
    return str(artifact_path), str(snapshot_path)


def read_text_file(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")

