"""Bounded version-tree lookup with verified preview hashes."""

import json
from .runtime import sha


def tree(store, job_id):
    store.job(job_id)
    values = {}
    for p in (store.root / "jobs").glob("*/job.json"):
        if len(values) >= 10000:
            raise ValueError("Job index exceeds bounded tree scan")
        if p.is_symlink() or p.parent.is_symlink():
            continue
        try:
            values[p.parent.name] = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
    root = job_id
    seen = set()
    while values[root].get("parent_job_id") in values:
        if root in seen:
            raise ValueError("Version ancestry cycle")
        seen.add(root)
        root = values[root]["parent_job_id"]
    selected = {root}
    while True:
        children = {
            key for key, v in values.items() if v.get("parent_job_id") in selected
        }
        if children <= selected:
            break
        selected |= children
    nodes = []
    for key in sorted(selected):
        data = values[key]
        name = (
            "preview.png"
            if data.get("kind") in ("vector", "lettering")
            else "poster.png"
        )
        entry = data.get("outputs", {}).get(name)
        preview = None
        if entry:
            digest = entry["sha256"] if isinstance(entry, dict) else entry
            p = store.job(key) / "output" / name
            if p.is_file() and not p.is_symlink() and sha(p) == digest:
                preview = dict(path=str(p), sha256=digest)
        nodes.append(
            dict(
                job_id=key,
                parent_job_id=data.get("parent_job_id"),
                status=data["status"],
                title=data["spec"].get("title"),
                preview=preview,
            )
        )
    return dict(root_job_id=root, selected_job_id=job_id, nodes=nodes)
