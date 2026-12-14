"""Handle verified ARM9 preview waits at the scheduler's slice boundary."""

from pathlib import Path


def stage_preview(runner: Path) -> None:
    src = runner / "src"
    header = src / "kma_preview.h"
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/preview.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    scheduler = src / "scheduler.cpp"
    text = scheduler.read_text(encoding="utf-8")
    gpu = src / "gpu3d.cpp"
    graphics = gpu.read_text(encoding="utf-8")
    idle = "bool kma_preview_geometry_idle() {"
    if idle not in graphics:
        start = "void nds_gpu3d_run(unsigned long long arm9_cycles) {"
        a = graphics.index("    const bool geometry_work =", graphics.index(start))
        b = graphics.index("    if (geometry_work)", a)
        helper = idle + """
    auto& g3 = g_nds.GPU.GPU3D;
""" + graphics[a:b] + """    return !geometry_work;
}

"""
        gpu.write_text(graphics.replace(start, helper + start), encoding="utf-8")
    marker = '#include "kma_preview.h"'
    if marker in text:
        return
    before = '#include "kma_deadlines.h"'
    resume = "        ++g_nds_dispatch_stats[cpu & 1].resume_dispatch;"
    if (text.count(before) != 1 or text.count(resume) != 1 or
            text.index("        nds_clear_unwinding();") > text.index(resume)):
        raise ValueError("Unexpected Switch scheduler resume")
    call = "run_slice(0, static_cast<uint32_t>(arm9_target - g_slot[0].cycles), arm9_entry);"
    signature = "void run_slice(int cpu, uint32_t quantum, KmaSliceState entry) {"
    if text.count(call) != 1 or text.count(signature) != 1:
        raise ValueError("Unexpected scheduler call")
    text = text.replace(call, call[:-2] + ", ev);")
    text = text.replace(signature, signature[:-3] + ", uint64_t event = 0) {")
    text = text.replace(before, before + "\n" + marker + """
bool kma_preview_geometry_idle();
extern "C" {
__attribute__((used, externally_visible)) uint64_t g_kma_preview_slices = 0;
__attribute__((used, externally_visible)) uint64_t g_kma_preview_extended = 0;
}""")
    text = text.replace(resume, """        // A successful wait consumes the complete slice. Fall back on
        // any change of code, flag, CPU state or scheduler deadline.
        if (pc - 0x022B6CD6u < 14u && cpu == 0 && !g_nds_force_tier3 &&
            entry == KmaSliceState::Run && g_nds_fast_limit == cap) {
            uint64_t extended = 0;
            if (!guard && event > (cap >> 1) && event - (cap >> 1) <= 1024u &&
                g_slot[1].started && !g_slot[1].halted && g_slot[1].cycles <= (cap >> 1) &&
                kma_slice_state(1) == KmaSliceState::Sleep &&
                nds_next_timer_overflow_time() >= event && kma_preview_geometry_idle())
                extended = event << 1;
            if (kma_preview_slice(extended)) {
                ++g_kma_preview_slices;
                if (extended && g_runtime_cycles >= extended) ++g_kma_preview_extended;
                break;
            }
        }
""" + resume)
    scheduler.write_text(text, encoding="utf-8")
