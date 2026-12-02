import json

from PIL import Image, ImageDraw
import pytest

from conversation_skills_mcp.recomposition import verify, check_bound, PATHS
from conversation_skills_mcp.runtime import Store, sha, write_json


def fixture(root):
    """Coherent transparent exports, with input order deliberately crossing groups."""
    root.mkdir(exist_ok=True)
    (root / "layers").mkdir()
    (root / "objects").mkdir()
    spec = dict(
        width=64,
        height=64,
        assets=[
            dict(id="title", group="title"),
            dict(id="low", group="subjects"),
            dict(id="high", group="subjects"),
        ],
        texts=[dict(id="text")],
    )
    colors = [
        ("low", (220, 30, 60, 180)),
        ("high", (40, 180, 80, 150)),
        ("title", (30, 50, 200, 255)),
        ("text", (255, 255, 255, 255)),
    ]
    for i, (key, color) in enumerate(colors):
        im = Image.new("RGBA", (64, 64))
        ImageDraw.Draw(im).rectangle((i * 4 + 8, i * 4 + 8, 45, 45), fill=color)
        im.save(root / "objects" / (key + ".png"))
    background = Image.new("RGBA", (64, 64), "white")
    background.save(root / "layers/background.png")
    full = background.copy()
    for group, keys in [
        ("subjects", ["low", "high"]),
        ("title", ["title"]),
        ("typography", ["text"]),
    ]:
        im = Image.new("RGBA", (64, 64))
        for key in keys:
            with Image.open(root / "objects" / (key + ".png")) as obj:
                im.alpha_composite(obj)
        im.save(root / "layers" / (group + ".png"))
        full.alpha_composite(im)
    full.save(root / "poster.png")
    return spec


def test_correct_order_and_transparent_exports_have_bound_recompositions(tmp_path):
    spec = fixture(tmp_path)
    result = verify(tmp_path, spec, write=True)
    assert result["status"] == "passed"
    assert result["object_order"] == [
        "objects/low.png",
        "objects/high.png",
        "objects/title.png",
        "objects/text.png",
    ]
    assert all(x["max_channel_delta"] == 0 for x in result["comparisons"].values())
    assert all((tmp_path / path).is_file() for path in PATHS)
    assert (
        Image.open(tmp_path / "recomposition/foreground.png").getpixel((0, 0))[3] == 0
    )


@pytest.mark.parametrize(
    "damage", ["order", "missing", "dimensions", "single_pixel", "alpha", "symlink"]
)
def test_export_failures_cannot_hide_behind_mean_error_or_white_background(
    tmp_path, damage
):
    spec = fixture(tmp_path)
    path = tmp_path / "objects/low.png"
    if damage == "order":
        spec["assets"] = [spec["assets"][0], spec["assets"][2], spec["assets"][1]]
    elif damage == "missing":
        path.unlink()
    elif damage == "dimensions":
        Image.new("RGBA", (16, 16)).save(path)
    elif damage == "single_pixel":
        with Image.open(path) as original:
            im = original.copy()
        im.putpixel((0, 0), (255, 0, 0, 255))
        im.save(path)
    elif damage == "alpha":
        # This remains identical over the white poster background.
        Image.new("RGBA", (64, 64), "white").save(tmp_path / "objects/text.png")
    elif damage == "symlink":
        path.rename(tmp_path / "elsewhere.png")
        path.symlink_to(tmp_path / "elsewhere.png")
    with pytest.raises(ValueError, match="Recomposition|recomposition"):
        verify(tmp_path, spec)


def completed(store, job_id):
    path = store.job(job_id)
    data = json.loads((path / "job.json").read_text())
    out = path / "output"
    verify(out, data["spec"], write=True)
    data.update(
        status="completed",
        outputs={
            str(p.relative_to(out)): dict(sha256=sha(p), bytes=p.stat().st_size)
            for p in out.rglob("*")
            if p.is_file()
        },
    )
    write_json(path / "job.json", data)
    return data


def test_runtime_finalize_binding_and_legacy_read_only_compatibility(tmp_path):
    store = Store(tmp_path / "store")
    job_id = "a" * 32
    job = store.root / "jobs" / job_id
    job.mkdir()
    out = job / "output"
    spec = fixture(out)
    (out / "poster.psd").write_bytes(b"8BPS-test-fixture")
    write_json(out / "native-report.json", dict(test_fixture=True))
    write_json(
        job / "job.json", dict(status="failed", spec=spec, export_contract_version=3)
    )
    assert store.finalize(job_id)["recomposition"]["status"] == "passed"
    data = json.loads((job / "job.json").read_text())
    assert set(PATHS) <= set(data["outputs"])
    data["outputs"].pop(PATHS[0])
    write_json(job / "job.json", data)
    with pytest.raises(ValueError, match="not bound"):
        store.verify(job_id)
    data["export_contract_version"] = 2
    write_json(job / "job.json", data)
    before = (job / "job.json").read_bytes()
    assert store.verify(job_id)["recomposition"]["status"] == "legacy_not_required"
    assert (job / "job.json").read_bytes() == before


def test_stale_reports_and_removed_source_binding_fail(tmp_path):
    store = Store(tmp_path / "store")
    job_id = "b" * 32
    job = store.root / "jobs" / job_id
    job.mkdir()
    spec = fixture(job / "output")
    write_json(
        job / "job.json", dict(status="prepared", spec=spec, export_contract_version=3)
    )
    data = completed(store, job_id)
    data["outputs"].pop("objects/low.png")
    with pytest.raises(ValueError, match="sources are not bound"):
        check_bound(job / "output", data)
    data = completed(store, job_id)
    report = job / "output" / PATHS[0]
    report.write_text("{}")
    with pytest.raises(ValueError, match="stale"):
        check_bound(job / "output", data)


def test_bad_native_exports_cannot_finalize(tmp_path):
    store = Store(tmp_path / "store")
    job_id = "c" * 32
    job = store.root / "jobs" / job_id
    job.mkdir()
    spec = fixture(job / "output")
    write_json(
        job / "job.json", dict(status="failed", spec=spec, export_contract_version=3)
    )
    Image.new("RGBA", (64, 64), "blue").save(job / "output/objects/low.png")
    with pytest.raises(ValueError, match="Recomposition differs"):
        store.finalize(job_id)
    assert json.loads((job / "job.json").read_text())["status"] == "failed"


def test_recovery_reuses_the_gate_without_native_dispatch(tmp_path, monkeypatch):
    from conversation_skills_mcp.recovery import recover
    import conversation_skills_mcp.photoshop as ps

    monkeypatch.setattr(ps, "_LOCK_DIR", tmp_path / "locks")
    monkeypatch.setattr(
        ps, "render_poster", lambda *a, **k: pytest.fail("Native relaunch")
    )
    store = Store(tmp_path / "store")
    job_id = "d" * 32
    job = store.root / "jobs" / job_id
    job.mkdir()
    spec = fixture(job / "output")
    (job / "output/poster.psd").write_bytes(b"8BPS-test-fixture")
    write_json(
        job / "output/native-report.json",
        dict(status="success", reopened=True, width=64, height=64),
    )
    write_json(
        job / "job.json",
        dict(status="failed", spec=spec, input_hashes={}, export_contract_version=3),
    )
    path = job / "output/objects/low.png"
    original = path.read_bytes()
    Image.new("RGBA", (64, 64), "blue").save(path)
    with pytest.raises(ValueError, match="Recomposition differs"):
        recover(store, job_id)
    assert json.loads((job / "job.json").read_text())["status"] == "failed"
    path.write_bytes(original)
    assert recover(store, job_id)["recomposition"]["status"] == "passed"
    assert not json.loads((job / "postprocess-recovery.json").read_text())[
        "native_relaunched"
    ]
