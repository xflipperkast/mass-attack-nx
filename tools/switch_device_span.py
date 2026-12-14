"""Reuse device state within a single Switch scheduler decision."""

from pathlib import Path


def _edit(path: Path, edits: list[tuple[str, str]]) -> None:
    original = text = path.read_text(encoding="utf-8")
    for old, new in edits:
        if path.name == "scheduler.cpp" and '#include "kma_preview.h"' in text:
            new = new.replace("KmaSliceState entry) {", "KmaSliceState entry, uint64_t event = 0) {")
            new = new.replace("cycles), arm9_entry);", "cycles), arm9_entry, ev);")
        if text.count(new) == 1:
            continue
        if text.count(old) != 1:
            raise ValueError(f"Unexpected {path.name} near {old[:80]!r}")
        text = text.replace(old, new)
    if original != text:
        path.write_text(text, encoding="utf-8")


def stage_device_span(runner: Path) -> None:
    src = runner / "src"
    if not (src / "kma_device_service.h").exists():
        raise ValueError("Switch timer staging must precede device span staging")
    header = src / "kma_device_span.h"
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/device_span.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    include = ('#include "io.h"', '#include "io.h"\n#include "kma_device_span.h"')
    _edit(src / "io.cpp", [
        include,
        ("uint64_t nds_next_timer_overflow_time() {", """uint64_t nds_next_timer_overflow_time() {
    // The timer banks already computed the next absolute overflow at
    // their last tick. Control writes, reset and import invalidate it.
    if (kma_timers[0].due && kma_timers[1].due)
        return std::min(kma_timers[0].due, kma_timers[1].due);"""),
        ("bool nds_dma_cpu_stalled(int cpu) { return dma_any_running(cpu & 1); }",
         """bool nds_dma_cpu_stalled(int cpu) { return dma_any_running(cpu & 1); }

KmaSliceState kma_slice_state(int cpu) {
    if (nds_dma_cpu_stalled(cpu)) return KmaSliceState::Dma;
    if (!nds_cpu_halted(cpu)) return KmaSliceState::Run;
    return nds_halt_wake_pending(cpu) ? KmaSliceState::Wake : KmaSliceState::Sleep;
}"""),
    ])
    _edit(src / "scheduler.cpp", [
        include,
        ("void run_slice(int cpu, uint32_t quantum) {",
         "void run_slice(int cpu, uint32_t quantum, KmaSliceState entry) {"),
        ("    if (nds_dma_cpu_stalled(cpu)) {\n        switch_to(cpu);",
         "    if (entry == KmaSliceState::Dma) {\n        switch_to(cpu);"),
        ("    if (nds_cpu_halted(cpu) && !nds_halt_wake_pending(cpu)) {",
         "    if (entry == KmaSliceState::Sleep) {"),
        ("    if (nds_cpu_halted(cpu)) {\n        nds_cpu_wake(cpu);",
         "    if (entry == KmaSliceState::Wake) {\n        nds_cpu_wake(cpu);"),
        ("        if (nds_dma_cpu_stalled(cpu)) {",
         """        const auto after_dispatch = kma_slice_state(cpu);
        if (after_dispatch == KmaSliceState::Dma) {"""),
        ("        if (nds_cpu_halted(cpu)) {",
         """        // A newly entered HALT incurs debt even if an IRQ is pending.
        if (after_dispatch != KmaSliceState::Run) {"""),
        ("    // Idle fast-forward: with both CPUs guest-halted, no wake pending and no",
         """    const auto arm9_entry = kma_slice_state(0);
    // Idle fast-forward: with both CPUs guest-halted, no wake pending and no"""),
        ("""        nds_cpu_halted(0) && !nds_halt_wake_pending(0) &&
        nds_cpu_halted(1) && !nds_halt_wake_pending(1) &&
        !nds_dma_cpu_stalled(0) && !nds_dma_cpu_stalled(1)) {""",
         """        arm9_entry == KmaSliceState::Sleep &&
        kma_slice_state(1) == KmaSliceState::Sleep) {"""),
        ("run_slice(0, static_cast<uint32_t>(arm9_target - g_slot[0].cycles));",
         "run_slice(0, static_cast<uint32_t>(arm9_target - g_slot[0].cycles), arm9_entry);"),
        ("run_slice(1, quantum);", "run_slice(1, quantum, kma_slice_state(1));"),
    ])
    _edit(src / "gpu3d.cpp", [
        ("""    {
    NdsEmuScopeIf emu_region(NDS_EMU_GEOM, geometry_work);
    g3.Run();
    }""", """    if (geometry_work) {
        NdsEmuScope emu_region(NDS_EMU_GEOM);
        g3.Run();
    } else {
        // GPU3D::Run's idle arm advances only its timestamp. Do not let
        // the next command consume cycles spent in this idle interval.
        g3.Timestamp = g_nds.ARM9Timestamp >> g_nds.ARM9ClockShift;
    }"""),
    ])
