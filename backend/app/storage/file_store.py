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


def write_web_artifact(artifact_id: str, text: str, original: str, original_type: str) -> tuple[str, str, str]:
    ensure_data_dirs()
    suffix = ".html" if original_type == "html" else ".raw"
    artifact_path = ARTIFACTS_DIR / f"{artifact_id}{suffix}"
    raw_text_path = ARTIFACTS_DIR / f"{artifact_id}.txt"
    snapshot_path = SNAPSHOTS_DIR / f"{artifact_id}{suffix}"
    artifact_path.write_text(original, encoding="utf-8")
    raw_text_path.write_text(text, encoding="utf-8")
    snapshot_path.write_text(original, encoding="utf-8")
    return str(artifact_path), str(raw_text_path), str(snapshot_path)


def write_screenshot(capture_id: str, raw: bytes) -> str:
    ensure_data_dirs()
    screenshot_path = SNAPSHOTS_DIR / f"{capture_id}.png"
    screenshot_path.write_bytes(raw)
    return str(screenshot_path)


def read_text_file(path: str | Path) -> str:
    return Path(path).read_text(encoding="utf-8")
