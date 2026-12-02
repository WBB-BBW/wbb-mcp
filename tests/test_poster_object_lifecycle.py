import json
import pytest
from conversation_skills_mcp.models import Poster, PosterRevision
from conversation_skills_mcp.revisions import revise_poster
from test_styled_lettering import fixture, complete_fixture


def parent(tmp_path):
    store, lettering = fixture(tmp_path)
    aid = lettering.glyphs[0].asset_id
    job = store.prepare(
        Poster(
            title="poster",
            width=200,
            height=120,
            assets=[
                dict(id="a", name="a", asset_id=aid, x=0, y=0, width=40),
                dict(id="b", name="b", asset_id=aid, x=70, y=0, width=40),
            ],
            texts=[dict(id="t", text="old", x=5, y=90, size=10)],
        )
    )
    complete_fixture(store, job)
    return store, job, aid


def asset(aid, id="c"):
    return dict(id=id, name=id, asset_id=aid, x=100, y=10, width=40)


def test_add_remove_order_and_delta_preserve_parent(tmp_path):
    store, p, aid = parent(tmp_path)
    path = store.job(p["job_id"])
    old = (path / "job.json").read_bytes()
    child = revise_poster(
        store,
        p["job_id"],
        PosterRevision(
            add_assets=[asset(aid), asset(aid, "d")],
            remove_asset_ids=["b"],
            asset_order=["d", "a", "c"],
            add_texts=[dict(id="new", text="new", x=1, y=90, size=10)],
            remove_text_ids=["t"],
            text_order=["new"],
        ),
    )
    data = json.loads((store.job(child["job_id"]) / "job.json").read_text())
    assert [a["id"] for a in data["spec"]["assets"]] == ["d", "a", "c"]
    assert [t["id"] for t in data["spec"]["texts"]] == ["new"]
    assert data["object_delta"]["removed_assets"] == ["b"] and data["review_required"]
    assert (path / "job.json").read_bytes() == old


def test_conflicts_and_incomplete_orders_create_no_child(tmp_path):
    store, p, aid = parent(tmp_path)
    for payload in [
        dict(add_assets=[asset(aid, "a")]),
        dict(add_assets=[asset(aid, "b")], remove_asset_ids=["b"]),
        dict(remove_asset_ids=["missing"]),
        dict(asset_order=["a"]),
        dict(asset_order=["a", "b", "missing"]),
        dict(add_assets=[asset(aid, "t")]),
        dict(add_assets=[asset(aid)], asset_changes=[dict(id="c", dx=1)]),
    ]:
        with pytest.raises(ValueError):
            revise_poster(store, p["job_id"], PosterRevision(**payload))
        assert len(list((store.root / "jobs").iterdir())) == 1
    for payload in [
        dict(remove_asset_ids=["a", "a"]),
        dict(remove_asset_ids=["a"], asset_changes=[dict(id="a", dx=1)]),
        dict(asset_order=["a", "a"]),
    ]:
        with pytest.raises(ValueError):
            PosterRevision(**payload)


def test_asset_cap_and_minimum_count_still_apply(tmp_path):
    store, p, aid = parent(tmp_path)
    with pytest.raises(ValueError):
        revise_poster(
            store,
            p["job_id"],
            PosterRevision(add_assets=[asset(aid, "x" + str(i)) for i in range(79)]),
        )
    with pytest.raises(ValueError):
        revise_poster(store, p["job_id"], PosterRevision(remove_asset_ids=["a", "b"]))
    assert len(list((store.root / "jobs").iterdir())) == 1


def test_removed_check_target_requires_explicit_checks_update(tmp_path):
    store, p, aid = parent(tmp_path)
    child = revise_poster(
        store, p["job_id"], PosterRevision(checks=dict(object_ids=["b"]))
    )
    complete_fixture(store, child)
    with pytest.raises(ValueError, match="Unknown poster check"):
        revise_poster(store, child["job_id"], PosterRevision(remove_asset_ids=["b"]))
    new = revise_poster(
        store,
        child["job_id"],
        PosterRevision(remove_asset_ids=["b"], checks=dict(object_ids=["a"])),
    )
    assert new["parent_job_id"] == child["job_id"]


def test_parent_changed_during_prepare_blocks_child_link(tmp_path, monkeypatch):
    store, p, aid = parent(tmp_path)
    real = store.prepare

    def racing(spec):
        result = real(spec)
        path = store.job(p["job_id"]) / "job.json"
        d = json.loads(path.read_text())
        d["spec"]["title"] = "external change"
        path.write_text(json.dumps(d))
        return result

    monkeypatch.setattr(store, "prepare", racing)
    with pytest.raises(ValueError, match="Parent changed"):
        revise_poster(store, p["job_id"], PosterRevision(add_assets=[asset(aid)]))
    children = [x for x in (store.root / "jobs").iterdir() if x.name != p["job_id"]]
    assert json.loads((children[0] / "job.json").read_text())["status"] == "failed"
