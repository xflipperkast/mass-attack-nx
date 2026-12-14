"""Publish per-window Switch CPU counters for frames above and below budget."""

from pathlib import Path


def stage_frame_profile(runner: Path) -> None:
    source = runner / "src/diagnostics.cpp"
    text = source.read_text(encoding="utf-8")
    header = source.with_name("kma_frame_profile.h")
    payload = (Path(__file__).resolve().parents[1] / "runtime/switch/frame_profile.h").read_bytes()
    if not header.exists() or header.read_bytes() != payload:
        header.write_bytes(payload)
    if '#include "kma_frame_profile.h"' in text:
        return
    edits = (
        ('#include "kma_frame_times.h"', '''#include "kma_frame_times.h"
#include "kma_frame_profile.h"
#include "io.h"

extern "C" {
__attribute__((used, externally_visible)) volatile KmaFrameSplit g_kma_frame_split{};
}'''),
        ("    static KmaFrameTimes intervals;", """    static KmaFrameTimes intervals;
    static KmaFrameProfile frame_profile;
    NdsSchedulerProfile frame_sched{};
    scheduler_profile(&frame_sched);
    frame_profile.record({stats.frames, stats.emu_ticks, g_insn_count[0], g_insn_count[1],
                          g_nds_dispatch_stats[0].dispatch_total,
                          g_nds_dispatch_stats[1].dispatch_total, frame_sched.rounds},
                         stats.freq, g_last_ticks == 0);"""),
        ("    intervals.write(g_perf, stats.freq);", """    intervals.write(g_perf, stats.freq);
    frame_profile.publish(g_kma_frame_split);"""),
    )
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"Expected staged Switch frame timing near {old[:80]!r}")
        text = text.replace(old, new)
    source.write_text(text, encoding="utf-8")
