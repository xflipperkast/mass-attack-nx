"""Keep a verified CPU deadline across IRQ writes that request no service."""

from pathlib import Path


def stage_poll(runner: Path) -> None:
    io = runner / "src/io.cpp"
    runtime = runner / "src/runtime_arm.cpp"
    before_io = devices = io.read_text(encoding="utf-8")
    before_arm = arm = runtime.read_text(encoding="utf-8")
    marker = "    // KMA IRQ rearm: a zero pending mask cannot shorten a live deadline."
    if marker not in devices:
        start = devices.index("inline void irq_recompute(int cpu) {")
        end = devices.index("\n}", start)
        comment = devices.index("    // RE-ARM SITE for the per-instruction cycle deadline", start, end)
        if devices[comment:end].count("runtime_clear_fast_limit();") != 1:
            raise ValueError("Unexpected IRQ rearm implementation")
        devices = devices[:comment] + marker + """
    // Keep an already-cleared deadline disarmed. Even a masked pending
    // interrupt must force the next tick to inspect CPSR.I.
    if (g_nds_irq_pending_cache[cpu]) runtime_clear_fast_limit();""" + devices[end:]
        restore = "    irq_recompute(0);\n    irq_recompute(1);\n    bus_fast_refresh();"
        if devices.count(restore) != 1:
            raise ValueError("Missing I/O state restore")
        devices = devices.replace(restore, "    runtime_clear_fast_limit();\n" + restore)

    tick = 'extern "C" void runtime_tick_slow(uint32_t cycles) {\n'
    edge = """    // A nonzero deadline certifies no pending IRQ and no HALT debt.
    // Crossing it only commits cycles. Devices advance at the scheduler
    // rendezvous, and the next instruction still checks for preemption.
    if (g_runtime_cycles < g_nds_fast_limit) {
        g_runtime_cycles += cycles;
        return;
    }
"""
    if tick + edge not in arm:
        if (arm.count(tick) != 1 or "if (cycles) g_nds_fast_limit = 0u;" not in arm or
                "g_nds_irq_pending_cache[g_nds_active] != 0u" not in arm):
            raise ValueError("Unexpected tick/deadline implementation")
        arm = arm.replace(tick, tick + edge)
    if arm != before_arm:
        runtime.write_text(arm, encoding="utf-8")
    if devices != before_io:
        io.write_text(devices, encoding="utf-8")
