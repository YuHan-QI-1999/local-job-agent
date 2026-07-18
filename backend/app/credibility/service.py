from __future__ import annotations

import json
from app.credibility.scoring import EVIDENCE_FORM_WEIGHTS, SOURCE_TYPE_WEIGHTS
from app.db.session import get_connection
from app.evidence.service import utc_now


DEFAULT_PROFILE_ID = "cred_default"


def ensure_default_profile() -> dict:
    now = utc_now()
    weights = {
        "source_type": SOURCE_TYPE_WEIGHTS,
        "evidence_form": EVIDENCE_FORM_WEIGHTS,
    }
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO credibility_profiles
            (id, name, weights_json, is_default, created_at, updated_at)
            VALUES (?, 'Default', ?, 1, ?, ?)
            """,
            (DEFAULT_PROFILE_ID, json.dumps(weights, ensure_ascii=False), now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM credibility_profiles WHERE id = ?", (DEFAULT_PROFILE_ID,)).fetchone()
        return {
            "id": row["id"],
            "name": row["name"],
            "weights": json.loads(row["weights_json"]),
            "is_default": bool(row["is_default"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def update_default_source_type_weights(source_type_weights: dict[str, float]) -> dict:
    profile = ensure_default_profile()
    weights = profile["weights"]
    source_weights = dict(weights.get("source_type", {}))
    allowed_keys = set(SOURCE_TYPE_WEIGHTS)
    for key, value in source_type_weights.items():
        if key not in allowed_keys:
            raise ValueError(f"Unknown source type: {key}")
        source_weights[key] = round(float(value), 3)
    weights["source_type"] = source_weights

    now = utc_now()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE credibility_profiles
            SET weights_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(weights, ensure_ascii=False), now, DEFAULT_PROFILE_ID),
        )
        conn.commit()
    finally:
        conn.close()
    return ensure_default_profile()
