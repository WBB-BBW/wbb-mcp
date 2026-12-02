"""Describe verified source structure; never claim these captions are a screen recording."""

import json


def describe(store, job_id):
    checked = store.verify(job_id)
    if checked["status"] != "completed":
        raise ValueError("Verify the native source first")
    data = json.loads((store.job(job_id) / "job.json").read_text())
    report = checked["native_report"]
    steps = [
        dict(
            id="background",
            text="完整背景已核验",
            evidence="background_bounds",
            value=report.get("background_bounds"),
        )
    ]
    for asset in report.get("assets", []):
        steps.append(
            dict(
                id=asset["id"],
                text="独立对象 " + asset["id"],
                evidence="native_report.assets",
                value=dict(
                    bounds=asset["bounds"],
                    material=asset.get("material"),
                    native_finish=asset.get("native_finish"),
                ),
            )
        )
    if report.get("text_count"):
        steps.append(
            dict(
                id="typography",
                text="独立辅助文字已核验",
                evidence="text_count",
                value=report["text_count"],
            )
        )
    steps.append(
        dict(
            id="reopen",
            text="源文件保存重开已通过",
            evidence="reopened",
            value=report.get("reopened"),
        )
    )
    return dict(
        job_id=job_id,
        steps=steps,
        source_outputs=data["outputs"],
        scope="Description of the verified source structure for a layer-build animation. Not live application actions or a screen recording.",
    )
