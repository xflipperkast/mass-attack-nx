"""Optional Switch profiling for the preview. Stage after the production patches."""

from pathlib import Path


def stage_font_profile(runner: Path) -> None:
    src = runner / "src"
    edits = {
        "scheduler.cpp": (
            ("void run_slice(int cpu, uint32_t quantum, KmaSliceState entry, uint64_t event = 0) {",
             """uint64_t font_sample_ns[5]{};
unsigned font_sample_countdown = 1;
struct FontSliceTimer {
    unsigned group = 0;
    ProfileClock::time_point start;
    explicit FontSliceTimer(int cpu, KmaSliceState entry) {
        if (cpu || entry == KmaSliceState::Sleep || --font_sample_countdown) return;
        font_sample_countdown = 31;
        const uint32_t pc = g_cur == 0 ? g_cpu.R[15] : g_slot[0].state.R[15];
        if (entry == KmaSliceState::Dma) group = 1;
        else if (pc - 0x0203F714u < 0x1AEu || pc - 0x020405E0u < 76u) group = 2;
        else if (pc - 0x0203F400u < 0xC00u) group = 3;
        else if (pc - 0x022B6CD6u < 14u) group = 4;
        else group = 5;
        start = ProfileClock::now();
    }
    ~FontSliceTimer() { if (group) profile_add(font_sample_ns[group-1], start); }
};

void run_slice(int cpu, uint32_t quantum, KmaSliceState entry, uint64_t event = 0) {
    FontSliceTimer sample_font(cpu, entry);"""),
            ('#include "kma_glyph_deadline.h"', '''#include "kma_glyph_deadline.h"

extern "C" uint64_t g_kma_row_counts[3], g_kma_glyph_counts[2];
extern "C" {
// Read completed records only. The last 8192 frames cover the entire preview.
__attribute__((used, externally_visible)) uint32_t g_kma_text_frames[8192][10]{};
}
extern "C" void kma_record_text(uint64_t frame, uint64_t now, uint64_t emu) {
    static uint64_t last_time, last_emu, last_pixels, last_rows;
    const uint64_t pixels = g_kma_row_counts[1] + g_kma_glyph_counts[1];
    auto& r = g_kma_text_frames[frame & 8191u];
    r[1] = now - last_time;
    r[2] = emu - last_emu;
    r[3] = pixels - last_pixels;
    r[4] = g_kma_row_counts[2] - last_rows;
    for (unsigned i = 0; i < 5; ++i) {
        r[5+i] = font_sample_ns[i];
        font_sample_ns[i] = 0;
    }
    last_time = now;
    last_emu = emu;
    last_pixels = pixels;
    last_rows = g_kma_row_counts[2];
    r[0] = frame;
}'''),
        ),
        "diagnostics.cpp": (
            ('#include "kma_frame_profile.h"', '''#include "kma_frame_profile.h"
extern "C" void kma_record_text(uint64_t frame, uint64_t now, uint64_t emu);'''),
            ("    static KmaFrameProfile frame_profile;", """    static KmaFrameProfile frame_profile;
    kma_record_text(stats.frames, stats.now_ticks, stats.emu_ticks);"""),
        ),
    }
    for name, changes in edits.items():
        file = src / name
        text = file.read_text(encoding="utf-8")
        if 'extern "C" void kma_record_text(' in text:
            continue
        for anchor, replacement in changes:
            if text.count(anchor) != 1:
                raise ValueError(f"Cannot locate {anchor} in {name}")
            text = text.replace(anchor, replacement)
        file.write_text(text, encoding="utf-8")
