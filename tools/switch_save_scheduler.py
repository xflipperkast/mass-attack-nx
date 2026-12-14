"""Specialize scheduling for the Switch runner while retaining device deadlines."""

from pathlib import Path


def _edit(path: Path, changes: list[tuple[str, str]]) -> None:
    original = text = path.read_text(encoding="utf-8")
    for old, new in changes:
        # The later round pass owns this calculation once staged.
        if ("uint64_t rtc_n =" in old and
                "const uint64_t periodic = kma_events.next(g_sys_timestamp);" in text):
            continue
        if text.count(new) == 1:
            continue
        if text.count(old) != 1:
            raise ValueError(f"Unexpected {path.name} near {old[:64]}")
        text = text.replace(old, new)
    if original != text:
        path.write_text(text, encoding="utf-8")


def stage_save_scheduler(runner: Path) -> None:
    src = runner / "src"
    # Floor(n * numerator / denominator) > now iff
    # n * numerator >= (now + 1) * denominator. Use the same ordinal
    # as nds_tick_rtc, including the fractional phase at exact edges.
    _edit(src / "scheduler.cpp", [
        ("""    uint64_t rtc_n = (g_sys_timestamp * kRtcDenominator) / kRtcNumerator + 1u;
    uint64_t rtc = (rtc_n * kRtcNumerator) / kRtcDenominator;
    while (rtc <= g_sys_timestamp) {
        ++rtc_n;
        rtc = (rtc_n * kRtcNumerator) / kRtcDenominator;
    }""", """    const uint64_t rtc_n =
        ((g_sys_timestamp + 1u) * kRtcDenominator - 1u) / kRtcNumerator + 1u;
    const uint64_t rtc = (rtc_n * kRtcNumerator) / kRtcDenominator;"""),
        ("    const uint64_t quantum=nds_native_event_quantum(",
         """#if defined(NDS_ARM9_DYNARMIC)
    const uint64_t quantum=nds_native_event_quantum("""),
        ("    performance_window_active=quantum>kIterCap;",
         """#else
    // The optional event windows are disabled in this build. Avoid
    // probing both CPUs and the geometry FIFO solely for their inputs.
    constexpr uint64_t quantum = kIterCap;
#endif
    performance_window_active=quantum>kIterCap;"""),
    ])
    # An outstanding IRQ precludes a published fast limit even when the
    # CPU has it masked. All other predicates here are read-only.
    _edit(src / "runtime_arm.cpp", [
        ("""        active_static_code_changed() ||     // guest rewrote executing code""",
         """        g_nds_irq_pending_cache[g_nds_active] != 0u ||
        active_static_code_changed() ||     // guest rewrote executing code"""),
        ("""        nds_dma_cpu_stalled(g_nds_active) ||  // DMA owns this CPU's bus slot
        g_nds_irq_pending_cache[g_nds_active] != 0u) {  // IRQ due at next tick""",
         """        nds_dma_cpu_stalled(g_nds_active)) {  // DMA owns this CPU's bus slot"""),
    ])
    _edit(src / "gpu3d.cpp", [
        ('#include "gpu3d.h"', '#include "gpu3d.h"\n#include "pc_profile.h"'),
        ("    ++g_gx_run_trace_count;", """    // Keep the debug-server geometry history for cpu-profile runs.
    if (!nds_pc_detail::g_enabled) return;
    ++g_gx_run_trace_count;"""),
    ])
