"""Tamper-evident hash-chained audit logging stored in SQLite."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.db import dumps_json, get_db, utc_now_iso
from app.security.secrets_manager import get_secrets_manager

GENESIS_HASH = "0" * 64


def _compute_entry_hash(
    prev_hash: str,
    timestamp: str,
    actor: str,
    role: str,
    action: str,
    resource: str,
    status: str,
    details_json: str,
) -> str:
    payload = "|".join([prev_hash, timestamp, actor, role, action, resource, status, details_json])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_audit(
    *,
    actor: str,
    role: str,
    action: str,
    resource: str,
    status: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Append a cryptographically chained audit event (secrets automatically redacted)."""
    db = get_db()
    secrets = get_secrets_manager()
    safe_details = secrets.redact_dict(details or {})
    details_json = dumps_json(safe_details)
    timestamp = utc_now_iso()

    with db.session() as conn:
        last = conn.execute(
            "SELECT entry_hash FROM audit_logs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev_hash = last["entry_hash"] if last else GENESIS_HASH
        entry_hash = _compute_entry_hash(
            prev_hash, timestamp, actor, role, action, resource, status, details_json
        )
        cur = conn.execute(
            """
            INSERT INTO audit_logs (timestamp, actor, role, action, resource, status, details_json, prev_hash, entry_hash)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (timestamp, actor, role, action, resource, status, details_json, prev_hash, entry_hash),
        )
        entry_id = cur.lastrowid

    return {
        "id": entry_id,
        "timestamp": timestamp,
        "actor": actor,
        "role": role,
        "action": action,
        "resource": resource,
        "status": status,
        "details": safe_details,
        "prev_hash": prev_hash,
        "entry_hash": entry_hash,
    }


def list_audit_logs(limit: int = 100) -> list[dict[str, Any]]:
    db = get_db()
    rows = db.query_all(
        "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
        (max(1, min(limit, 500)),),
    )
    results = []
    for r in rows:
        results.append(
            {
                "id": r["id"],
                "timestamp": r["timestamp"],
                "actor": r["actor"],
                "role": r["role"],
                "action": r["action"],
                "resource": r["resource"],
                "status": r["status"],
                "details": json.loads(r["details_json"]),
                "prev_hash": r["prev_hash"],
                "entry_hash": r["entry_hash"],
            }
        )
    return results


def verify_audit_chain() -> dict[str, Any]:
    """Verify the cryptographic integrity of the entire audit log chain."""
    db = get_db()
    rows = db.query_all("SELECT * FROM audit_logs ORDER BY id ASC")
    expected_prev = GENESIS_HASH
    for idx, r in enumerate(rows):
        if r["prev_hash"] != expected_prev:
            return {
                "valid": False,
                "total_entries": len(rows),
                "broken_at_id": r["id"],
                "reason": f"prev_hash mismatch at entry {r['id']} (index {idx})",
            }
        recomputed = _compute_entry_hash(
            r["prev_hash"],
            r["timestamp"],
            r["actor"],
            r["role"],
            r["action"],
            r["resource"],
            r["status"],
            r["details_json"],
        )
        if recomputed != r["entry_hash"]:
            return {
                "valid": False,
                "total_entries": len(rows),
                "broken_at_id": r["id"],
                "reason": f"entry_hash tampering detected at entry {r['id']}",
            }
        expected_prev = r["entry_hash"]

    return {
        "valid": True,
        "total_entries": len(rows),
        "head_hash": expected_prev,
        "reason": "All audit entries verified via SHA-256 hash chain.",
    }
