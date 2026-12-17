"""Re-score in the background when a job's profile changes (Section 3.5)."""

from __future__ import annotations

import threading

from ..errors import EngineError
from . import match


def job_changed(state, job_id: str) -> str | None:
    """Repeat the job's latest match against the new version, with the same settings.
    Returns the new run id, or None when the job was never matched."""
    last = state.db.query_one(
        "SELECT deep, top_n, pool_id FROM match_runs WHERE job_id = ? AND kind = 'rank'"
        " ORDER BY started_at DESC LIMIT 1",
        (job_id,),
    )
    if not last:
        return None
    return launch(state, job_id, deep=bool(last["deep"]), top_n=last["top_n"],
                  pool_id=last["pool_id"])  # fmt: skip


def launch(state, job_id: str, *, deep: bool, top_n: int, pool_id: str | None = None,
           regenerate: bool = False) -> str:  # fmt: skip
    """Stages 1–2 now; stage 3 in a background thread (synchronously in tests). Deep
    evaluation is skipped, with the reason recorded, when the cloud AI is unavailable."""
    settings = state.settings()
    reason = None
    if deep and settings.local_only:
        deep, reason = False, "local_only"
    llm = prompt = None
    if deep:
        try:
            state.provider_factory()  # raises when no API key is set
            llm = state.llm()
            prompt = state.prompts.get(match.PROMPT_NAME, match.PROMPT_VERSION)
        except EngineError as e:
            deep, reason = False, e.code
    run = match.start_run(state.search_context(), job_id, deep=deep, top_n=top_n,
                          pool_id=pool_id)  # fmt: skip
    if reason:
        state.db.execute(
            "UPDATE match_runs SET error_code = ? WHERE id = ?",
            (f"deep_skipped:{reason}", run["id"]),
        )
    if run["status"] == "running":

        def work() -> None:
            match.execute_run(state.db, llm, prompt, run["id"], language=settings.language,
                              use_cache=not regenerate)  # fmt: skip

        if state.autostart_workers:
            threading.Thread(target=work, name="match", daemon=True).start()
        else:
            work()
    return run["id"]
