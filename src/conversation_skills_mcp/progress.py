"""Read the last stage reported by our fixed native template; never infer percentages."""

import json


def snapshot(path, data):
    native = None
    file = path / "output/native-progress.json"
    if file.is_file() and not file.is_symlink():
        try:
            value = json.loads(file.read_text(encoding="utf-8-sig"))
            if isinstance(value.get("stage"), str) and isinstance(
                value.get("at_ms"), (int, float)
            ):
                native = value
        except (OSError, ValueError, AttributeError):
            # Readers may catch the native file during an in-place write.
            pass
    state = data["status"]
    action = {
        "prepared": "render when the native app is available",
        "running": "wait or inspect existing native execution; do not relaunch",
        "uncertain": "inspect native app and partial outputs; do not relaunch",
        "failed": "inspect failure evidence; create a new version only after diagnosis",
        "completed": "inspect review packet, record review and package",
    }.get(state, "inspect saved evidence")
    from .execution import inspect

    return dict(
        execution=inspect(path, data),
        saved_status=state,
        last_native_stage=native,
        next_step=action,
        scope="Last saved/reporting evidence only, not a native-process liveness guarantee or a completion percentage",
    )


async def execute(store, job_id, operation, context):
    """Shield native work from client cancellation; report only observed stage changes."""
    import asyncio

    task = asyncio.create_task(asyncio.to_thread(operation, job_id))
    _ACTIVE.add(task)

    def finished(task):
        _ACTIVE.discard(task)
        if not task.cancelled():
            task.exception()  # Retrieve errors even after client cancellation.

    task.add_done_callback(finished)

    async def notify(**kwargs):
        try:
            await context.report_progress(**kwargs)
        except Exception:
            pass  # A disconnected notification transport cannot abort native execution.

    previous = None
    counter = 0
    try:
        while not task.done():
            path = store.job(job_id)
            data = json.loads((path / "job.json").read_text())
            native = snapshot(path, data)["last_native_stage"]
            if native and native != previous:
                counter += 1
                await notify(progress=counter, total=None, message=native["stage"])
                previous = native
            await asyncio.wait([task], timeout=0.25)
        result = await asyncio.shield(task)
        await notify(
            progress=counter + 1,
            total=None,
            message="operation returned: " + result.get("status", "unknown"),
        )
        return result
    except asyncio.CancelledError:
        from .runtime import write_json
        from .execution import now

        write_json(
            store.job(job_id) / "client-cancellation.json",
            {"requested_at": now(), "native_stopped": False},
        )
        # Underlying operation retains its job/native lock and records its actual outcome.
        raise


_ACTIVE = set()
