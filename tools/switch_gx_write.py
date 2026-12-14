"""Route ARM9 geometry words directly from the Switch bus to the 3D device."""

from pathlib import Path


def stage_gx_write(runner: Path) -> None:
    source = runner / "src/bus.cpp"
    text = source.read_text(encoding="utf-8")
    if "nds_native_gx_command(addr, 4u)" in text:
        return
    edits = (
        ('#include "io.h"', '''#include "io.h"
#include "arm9_native_options.h"
#include "gpu3d.h"
#include "scheduler.h"'''),
        ("""    ring_push(1, 4, addr, val);
    if (uint8_t* p = resolve(addr, 4)) {""",
         """    ring_push(1, 4, addr, val);
    // ARM9's aligned geometry ports cannot alias VRAM, card, Wi-Fi or
    // engine A/B registers. CP15 can place DTCM here, so retain normal
    // resolution in that case. ARM7 uses the same addresses for sound.
    if (nds_native_gx_command(addr, 4u) && g_nds_active == NDS_ARM9 &&
        !(g_cp15.dtcm_enable && addr >= g_cp15.dtcm_base &&
          addr - g_cp15.dtcm_base < g_cp15.dtcm_size)) {
        // Keep the io_write / nds_io_write observer and fence order. The
        // device still handles each word at the current guest timestamp.
        nds_pc_profile_note_mmio(g_nds_active, addr, true);
        scheduler_performance_io_fence();
        nds_gpu3d_write(addr, val, 4u);
        return;
    }
    if (uint8_t* p = resolve(addr, 4)) {"""),
    )
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"Unexpected Switch bus implementation near {old[:80]!r}")
        text = text.replace(old, new)
    source.write_text(text, encoding="utf-8")
