"""Coalesce deko3d scanline worker wakeups without delaying DS state."""

from pathlib import Path


def stage_save_graphics(runner: Path) -> None:
    source = runner / "src/gpu2d.cpp"
    text = source.read_text(encoding="utf-8")
    if "const bool notify_scanline_worker =" in text:
        return
    edits = (
        ("""        pool->done.fetch_add(1, std::memory_order_acq_rel);
        {
            std::lock_guard<std::mutex> lock(pool->m);
        }
        pool->done_cv.notify_all();""",
         """        const auto completed = pool->done.fetch_add(1, std::memory_order_acq_rel) + 1;
        // Only the scheduler drains, and it stops publishing until every
        // line through head is done. Partial progress cannot end its wait.
        if (completed == pool->head.load(std::memory_order_acquire)) {
            {
                std::lock_guard<std::mutex> lock(pool->m);
            }
            pool->done_cv.notify_one();
        }"""),
        ("""    // Publish under the mutex: a worker that has already evaluated its
    // predicate and is between that check and its wait would otherwise miss
    // the notification and sleep with work queued.
    {
        std::lock_guard<std::mutex> lock(pool->m);
        pool->head.store(head + 1, std::memory_order_release);
    }""",
         """    // Publish every line immediately so active workers and guest
    // fences can claim it. Wake a sleeping worker every fourth line.
    // Capture lines and the final visible line always wake a worker.
    const bool notify_scanline_worker = !g_deko_enabled || job.cap ||
                                        (y & 3) == 3 || y == 0;
    pool->head.store(head + 1, std::memory_order_release);"""),
        ("""    ++g_threaded_lines;
    pool->work_cv.notify_one();""",
         """    ++g_threaded_lines;
    if (notify_scanline_worker) {
        // Pair with the worker's locked predicate check before notifying.
        {
            std::lock_guard<std::mutex> lock(pool->m);
        }
        pool->work_cv.notify_one();
    }"""),
    )
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"Unexpected Switch scanline worker near {old[:80]!r}")
        text = text.replace(old, new)
    source.write_text(text, encoding="utf-8")
