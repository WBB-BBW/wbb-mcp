import asyncio
import json
import threading
from PIL import Image
import pytest
from conversation_skills_mcp.textures import create
from conversation_skills_mcp.runtime import sha, write_json
from conversation_skills_mcp.progress import execute
from test_styled_lettering import fixture, complete_fixture
from conversation_skills_mcp.recovery import recover


def test_textures_independent_of_render_order_and_do_not_touch_sources(tmp_path):
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    create(a, 40, 50, 123, "asset1", 25)
    create(b, 40, 50, 123, "asset1", 25)
    assert sha(a) == sha(b)
    create(b, 40, 50, 123, "asset2", 25)
    assert sha(a) != sha(b)


def test_cancelled_client_keeps_native_worker_alive(tmp_path):
    async def run():
        store, spec = fixture(tmp_path)
        job = store.prepare_styled(spec)
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        class Context:
            async def report_progress(self, **kwargs):
                pass

        def operation(job_id):
            started.set()
            release.wait(3)
            finished.set()
            return dict(status="completed")

        task = asyncio.create_task(execute(store, job["job_id"], operation, Context()))
        await asyncio.to_thread(started.wait, 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not finished.is_set()
        release.set()
        assert await asyncio.to_thread(finished.wait, 2)

    asyncio.run(run())


def test_recovery_blocks_uncertain_and_preserves_native_bytes(tmp_path, monkeypatch):
    import conversation_skills_mcp.photoshop as ps

    monkeypatch.setattr(ps, "_LOCK_DIR", tmp_path / "locks")
    store, spec = fixture(tmp_path)
    job = store.prepare_styled(spec)
    complete_fixture(store, job)
    p = store.job(job["job_id"])
    data = json.loads((p / "job.json").read_text())
    data["status"] = "uncertain"
    write_json(p / "job.json", data)
    with pytest.raises(ValueError, match="eligible"):
        recover(store, job["job_id"])
    data["status"] = "failed"
    write_json(p / "job.json", data)
    write_json(
        p / "output/native-report.json",
        dict(status="success", reopened=True, width=200, height=120, test_fixture=True),
    )
    for name in [
        "layers/background.png",
        "layers/subjects.png",
        "layers/title.png",
        "layers/typography.png",
        "transparent.png",
        "silhouette-check.png",
    ]:
        file = p / "output" / name
        file.parent.mkdir(exist_ok=True)
        Image.new("RGBA", (200, 120), "white").save(file)
    before = sha(p / "output/poster.psd")
    result = recover(store, job["job_id"])
    assert result["status"] == "completed"
    assert sha(p / "output/poster.psd") == before
    assert not json.loads((p / "postprocess-recovery.json").read_text())[
        "native_relaunched"
    ]
