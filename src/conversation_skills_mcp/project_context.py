"""Optional, workspace-local user usage context; never reads chat history itself."""

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import Field

from .models import Model
from .runtime import Store


class SourceThread(Model):
    thread_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    title: str = Field(min_length=1, max_length=200)
    project_id: str = Field(min_length=1, max_length=100)
    host_id: str = Field(min_length=1, max_length=100)


class ProjectContext(Model):
    schema_version: Literal[1] = 1
    kind: Literal["user_usage_binding"] = "user_usage_binding"
    mcp_name: Literal["WBB"] = "WBB"
    project_root: str = Field(min_length=1, max_length=4096)
    development_root: str = Field(min_length=1, max_length=4096)
    output_root: str = Field(min_length=1, max_length=4096)
    known_output_relocations: dict[str, str] = Field(
        default_factory=dict, max_length=100
    )
    source_thread: SourceThread
    updated_at: str = Field(min_length=1, max_length=80)
    confirmed_preferences: list[str] = Field(max_length=30)
    read_before_upgrading: list[str] = Field(max_length=20)
    feedback_uri: Literal["creative://usage-feedback"] = "creative://usage-feedback"


class ConnectionObservation(Model):
    observed_at: str = Field(min_length=1, max_length=80)
    connection_scope: Literal[
        "current_chat", "fresh_connection", "registered_launcher", "local_source"
    ]
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    build_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    instance_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    tool_count: int | None = Field(default=None, ge=0, le=10000)
    tool_schema_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class FeedbackEntry(Model):
    id: str = Field(pattern=r"^[A-Z0-9_-]{1,64}$")
    classification: Literal[
        "user_requirement",
        "user_rejection",
        "user_feedback",
        "delivered_unconfirmed",
        "technical_evidence",
        "open_issue",
    ]
    summary: str = Field(min_length=1, max_length=3000)
    source: str = Field(min_length=1, max_length=500)
    user_quote: str | None = Field(default=None, max_length=2000)
    observations: list[ConnectionObservation] = Field(
        default_factory=list, max_length=50
    )
    evidence: list[str] = Field(default_factory=list, max_length=20)
    evidence_sha256: dict[str, str] = Field(default_factory=dict, max_length=20)
    expected_behavior: str = Field(min_length=1, max_length=3000)
    development_action: str = Field(min_length=1, max_length=3000)


class UsageFeedback(Model):
    schema_version: Literal[1] = 1
    source_thread_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    updated_at: str = Field(min_length=1, max_length=80)
    entries: list[FeedbackEntry] = Field(max_length=1000)


def read_local_context(kind: Literal["binding", "feedback"], root: Path | None = None):
    store = Store(
        root
        or (
            Path(os.environ["WBB_CONTEXT_ROOT"])
            if os.environ.get("WBB_CONTEXT_ROOT")
            else None
        )
    )
    name, model = (
        ("project-context.json", ProjectContext)
        if kind == "binding"
        else ("usage-feedback.json", UsageFeedback)
    )
    path = store.root / name
    if path.is_symlink():
        raise ValueError("Usage context must be a workspace-local regular file")
    if not path.exists():
        return {"status": "not_configured", "workspace": str(store.root)}
    if not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Invalid or oversized usage context")
    data = model.model_validate_json(path.read_text(encoding="utf-8"))
    return {
        "status": "configured",
        "data": data.model_dump(mode="json"),
        "scope": "workspace-local recorded evidence; no background chat synchronization; current user instructions take precedence",
    }


def resource(kind: Literal["binding", "feedback"]):
    return json.dumps(read_local_context(kind), ensure_ascii=False)


def write_feedback(path: Path, value: dict, expected_sha256: str):
    """Validate before atomic replacement; reject stale read-modify-write records."""
    from .runtime import sha, write_json
    import fcntl

    checked = UsageFeedback.model_validate(value).model_dump(mode="json")
    if (
        len(json.dumps(checked, ensure_ascii=False, indent=2).encode("utf-8"))
        > 2 * 1024 * 1024
    ):
        raise ValueError("Feedback exceeds resource size limit")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Feedback must be an existing regular file")
    # Serialize cooperating writers; compare under the lock, before replacement.
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if sha(path) != expected_sha256:
            raise ValueError("Feedback changed; read again before writing")
        write_json(path, checked)


def migrate_legacy_feedback(path: Path, evidence_root: Path):
    """Lossless migration of known historical connection fields, never arbitrary extras."""
    from .runtime import sha, write_json
    import uuid

    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Invalid feedback source")
    original = path.read_bytes()
    value = json.loads(original)
    legacy = {
        "observed_at",
        "observed_connected_version",
        "observed_local_version",
        "verification",
        "user_reload_request",
        "last_checked_at",
        "latest_connected_version",
        "registered_launcher_verified_version",
        "registered_launcher_tool_count",
        "resolution_status",
    }
    changed = []
    folder = evidence_root / ("feedback-migration-" + uuid.uuid4().hex)
    raw_path = folder / "original.json"
    for entry in value.get("entries", []):
        extras = set(entry) - set(FeedbackEntry.model_fields)
        if extras - legacy:
            raise ValueError(
                "Unknown legacy fields; migration requires explicit mapping"
            )
        if extras:
            changed.append(entry["id"])
            for key in extras:
                del entry[key]
            entry.setdefault("evidence", []).append(str(raw_path))
            import hashlib

            entry.setdefault("evidence_sha256", {})[str(raw_path)] = hashlib.sha256(
                original
            ).hexdigest()
    UsageFeedback.model_validate(value)
    if not changed:
        return {"status": "already_valid", "changed": []}
    folder.mkdir(parents=True, exist_ok=False)
    raw_path.write_bytes(original)
    digest = sha(raw_path)
    # Validates again, locks and compares original digest before replacing.
    write_feedback(path, value, digest)
    report = {
        "status": "migrated",
        "changed": changed,
        "original_path": str(raw_path),
        "sha256": digest,
        "scope": "Original observation values retained verbatim in evidence; no runtime state inferred",
    }
    write_json(folder / "migration.json", report)
    return report
