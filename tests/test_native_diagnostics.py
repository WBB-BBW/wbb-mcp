import json
from conversation_skills_mcp import diagnostics as diag
from conversation_skills_mcp.runtime import Store


def fixture(tmp_path):
    store = Store(tmp_path / "work")
    state = tmp_path / "state"
    state.mkdir()
    output = store.root / "jobs" / ("a" * 32) / "output"
    output.mkdir(parents=True)
    marker = state / "illustrator-uncertain.json"
    record = dict(
        job_id="a" * 32,
        run_id="b" * 32,
        parent_run_id="c" * 32,
        instance_id="other",
        started_at="now",
        output=str(output),
    )
    marker.write_text(json.dumps(record))
    (output / "native-dispatch.json").write_text(json.dumps(record))
    (output.parent / "job.json").write_text(
        json.dumps(
            dict(
                job_id="a" * 32,
                status="uncertain",
                current_run_id="c" * 32,
                spec={"large_private_geometry": ["x" * 10000]},
            )
        )
    )
    return store, state, output, marker


def test_late_success_is_bounded_candidate_never_retry(tmp_path):
    store, state, out, marker = fixture(tmp_path)
    (out / "native-report.json").write_text('{"status":"success","reopened":true}')
    for n in ["artwork.ai", "artwork.pdf"]:
        (out / n).write_bytes(b"not validated native bytes")
    before = {p: p.read_bytes() for p in out.parent.rglob("*") if p.is_file()}
    marker_before = marker.read_bytes()
    result = diag.inspect_illustrator(store, state)
    assert result["classification"] == "late_native_success_candidate"
    assert not result["safe_to_retry"] and result["native_execution"] == "unknown"
    assert result["snapshot_consistent"]
    assert result["instance_relation"] == "other_or_unknown_instance"
    assert "spec" not in result["job"]["data"]
    assert len(json.dumps(result)) < 6000
    assert marker.read_bytes() == marker_before
    assert all(p.read_bytes() == value for p, value in before.items())


def test_foreign_receipt_and_new_current_run_cannot_be_adopted(tmp_path):
    store, state, out, marker = fixture(tmp_path)
    receipt = json.loads((out / "native-dispatch.json").read_text())
    receipt["instance_id"] = "unexpected-instance"
    (out / "native-dispatch.json").write_text(json.dumps(receipt))
    result = diag.inspect_illustrator(store, state)
    assert result["classification"] == "identity_conflict"
    assert "receipt_instance_id" in result["identity_conflicts"]
    job = json.loads((out.parent / "job.json").read_text())
    job["current_run_id"] = "d" * 32
    (out.parent / "job.json").write_text(json.dumps(job))
    assert (
        "job_current_run"
        in diag.inspect_illustrator(store, state)["identity_conflicts"]
    )


def test_changed_marker_snapshot_is_not_actionable(tmp_path, monkeypatch):
    store, state, out, marker = fixture(tmp_path)
    real = diag.read_record
    count = 0

    def changing(path):
        nonlocal count
        if path == marker:
            count += 1
            if count == 2:
                marker.write_text('{"run_id":"replacement"}')
        return real(path)

    monkeypatch.setattr(diag, "read_record", changing)
    result = diag.inspect_illustrator(store, state)
    assert result["classification"] == "evidence_changed_during_read"
    assert not result["snapshot_consistent"] and not result["safe_to_retry"]


def test_partial_error_and_malformed_records(tmp_path):
    store, state, out, marker = fixture(tmp_path)
    assert (
        diag.inspect_illustrator(store, state)["classification"]
        == "awaiting_native_evidence"
    )
    (out / "native-report.json").write_text('{"status":"success","reopened":true}')
    assert (
        diag.inspect_illustrator(store, state)["classification"]
        == "partial_native_evidence"
    )
    (out / "native-report.json").write_text('{"status":"error"}')
    assert (
        diag.inspect_illustrator(store, state)["classification"]
        == "native_error_reported"
    )
    marker.write_text("[]")
    assert (
        diag.inspect_illustrator(store, state)["classification"]
        == "missing_or_invalid_marker"
    )
    assert diag.read_record(marker)["state"] == "invalid_record_type"


def test_symlink_report_is_not_read(tmp_path):
    store, state, out, marker = fixture(tmp_path)
    secret = tmp_path / "secret"
    secret.write_text('{"status":"success","private":"secret"}')
    (out / "native-report.json").symlink_to(secret)
    result = diag.inspect_illustrator(store, state)
    assert result["native_report"]["state"] == "missing_or_invalid"
    assert "secret" not in json.dumps(result)
