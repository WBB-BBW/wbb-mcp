import json
import pytest
from PIL import Image
from conversation_skills_mcp.runtime import Store
from conversation_skills_mcp.models import Poster


@pytest.mark.parametrize("state", ["busy", "unavailable"])
def test_prelaunch_failure_can_continue_without_duplicate_native_output(
    tmp_path, monkeypatch, state
):
    import conversation_skills_mcp.photoshop as ps

    p = tmp_path / "source.png"
    Image.new("RGBA", (30, 40), "blue").save(p)
    store = Store(tmp_path / "store")
    aid = store.import_asset(str(p))["asset_id"]
    job = store.prepare(
        Poster(
            title="WBB",
            width=100,
            height=100,
            assets=[dict(id="one", name="one", asset_id=aid, x=0, y=0, width=30)],
        )
    )
    calls = []

    def unavailable(*args):
        calls.append(args)
        return dict(status=state)

    monkeypatch.setattr(ps, "render_poster", unavailable)
    assert store.render(job["job_id"])["retryable"]
    assert store.render(job["job_id"])["retryable"]
    assert len(calls) == 2
    assert not (store.job(job["job_id"]) / "output").exists()
    assert (
        json.loads((store.job(job["job_id"]) / "job.json").read_text())["status"]
        == "prepared"
    )


def test_uncertain_native_result_cannot_be_retried(tmp_path, monkeypatch):
    import conversation_skills_mcp.photoshop as ps

    p = tmp_path / "source.png"
    Image.new("RGBA", (30, 40), "blue").save(p)
    store = Store(tmp_path / "store")
    aid = store.import_asset(str(p))["asset_id"]
    job = store.prepare(
        Poster(
            title="WBB",
            assets=[dict(id="one", name="one", asset_id=aid, x=0, y=0, width=30)],
        )
    )
    calls = []

    def uncertain(*args):
        calls.append(args)
        return dict(status="uncertain")

    monkeypatch.setattr(ps, "render_poster", uncertain)
    with pytest.raises(RuntimeError):
        store.render(job["job_id"])
    with pytest.raises(ValueError, match="already attempted"):
        store.render(job["job_id"])
    assert len(calls) == 1


def test_reported_native_stage_is_evidence_not_process_liveness(tmp_path):
    from conversation_skills_mcp.progress import snapshot

    path = tmp_path / "job"
    out = path / "output"
    out.mkdir(parents=True)
    assert snapshot(path, {"status": "running"})["last_native_stage"] is None
    f = out / "native-progress.json"
    f.write_text("{partial")
    assert snapshot(path, {"status": "running"})["last_native_stage"] is None
    f.write_text(
        json.dumps(dict(stage="source_saved", at_ms=123, completed=0, total=None))
    )
    current = snapshot(path, {"status": "uncertain"})
    assert current["last_native_stage"]["stage"] == "source_saved"
    assert "do not relaunch" in current["next_step"]


def test_job_filter_pagination_and_last_stage(tmp_path, monkeypatch):
    from conversation_skills_mcp.server import list_jobs, get_job

    monkeypatch.setenv("CREATIVE_WORKSPACE", str(tmp_path / "store"))
    p = tmp_path / "image.png"
    Image.new("RGBA", (30, 40), "blue").save(p)
    store = Store()
    aid = store.import_asset(str(p))["asset_id"]
    for i in range(3):
        store.prepare(
            Poster(
                title="test" + str(i),
                assets=[dict(id="one", name="one", asset_id=aid, x=0, y=0, width=30)],
            )
        )
    result = list_jobs(status="prepared", kind="poster", limit=2).data
    assert len(result["jobs"]) == 2 and result["next_offset"] == 2
    assert len(list_jobs(offset=2).data["jobs"]) == 1
    assert not list_jobs(status="completed").data["jobs"]
    detail = get_job(result["jobs"][0]["job_id"]).data
    assert detail["progress"]["saved_status"] == "prepared"
    assert detail["progress"]["last_native_stage"] is None
