"""Batch timer arithmetic between observable Switch runtime events."""

from pathlib import Path


def stage_device_service(runner: Path) -> None:
    source = runner / "src/io.cpp"
    text = source.read_text(encoding="utf-8")
    include = '#include "kma_device_service.h"'
    if include not in text:
        # All other consumers inspect deadlines only. A timer advances
        # linearly until overflow, so those absolute deadlines stay valid.
        edits = (
            ("void nds_io_reset() {", include + "\n\nvoid nds_io_reset() {"),
            ("    g_timer_last[0] = g_timer_last[1] = 0;",
             "    g_timer_last[0] = g_timer_last[1] = 0;\n    kma_reset_timer_banks();"),
            ("    g_display_last = in.display_last;",
             "    g_display_last = in.display_last;\n    kma_reset_timer_banks();"),
            ("    *out = NdsIoCoreSaveState{};",
             "    kma_flush_timers(0);\n    kma_flush_timers(1);\n    *out = NdsIoCoreSaveState{};"),
            ("void nds_timer_debug_state(int cpu, NdsTimerDebugState out[4]) {",
             "void nds_timer_debug_state(int cpu, NdsTimerDebugState out[4]) {\n"
             "    kma_flush_timers(cpu & 1);"),
            ("""void nds_tick_timers(int cpu, unsigned long long cpu_cycles) {
    cpu &= 1;
    // ARM9 timestamps are in the 2x CPU clock; timers use system cycles.
    const unsigned long long cyc = cpu == 0 ? (cpu_cycles >> 1u) : cpu_cycles;""",
             "static void kma_advance_timers(int cpu, unsigned long long cyc) {"),
            ("\n        nds_tick_timers(cpu, g_runtime_cycles);",
             "\n        kma_timer_mmio(cpu, g_runtime_cycles);"),
            ("if (writes_ctrl) nds_tick_timers(cpu, g_runtime_cycles);",
             "if (writes_ctrl) kma_timer_mmio(cpu, g_runtime_cycles);"),
            ("            T.ctrl = newctrl;",
             "            T.ctrl = newctrl;\n            kma_timers[cpu].due = 0;"),
        )
        for old, new in edits:
            if text.count(old) != 1:
                raise ValueError(f"Unexpected timer implementation near {old!r}")
            text = text.replace(old, new)
        source.write_text(text, encoding="utf-8")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/device_service.h").read_bytes()
    dest = runner / "src/kma_device_service.h"
    if not dest.exists() or dest.read_bytes() != data:
        dest.write_bytes(data)
