"""Install the Thumb 4bpp tile clear before the preview reader."""

from pathlib import Path


def stage_font_outer(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    header = source.with_name("kma_font_outer.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/font_outer.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    if '#include "kma_font_outer.h"' in text:
        return
    edits = (
        ('#include "kma_glyph.h"', '''#include "kma_glyph.h"
extern "C" void kma_arm9_boot_tfunc_0203F648(void);
extern "C" void kma_arm9_boot_afunc_020493CC(void);
extern "C" { __attribute__((used, externally_visible)) uint64_t g_kma_outer_counts[3] = {}; }
#include "kma_font_outer.h"'''),
        ("            const bool preview_returned =", """            if (pc == 0x0203F648u && thumb &&
                guard_scope.ready == kma_arm9_boot_tfunc_0203F648 &&
                kma_font_outer(guard_scope.active)) {
                target_pc = g_cpu.R[15] | 1u;
                continue;
            }
            const bool preview_returned ="""),
    )
    for anchor, replacement in edits:
        if text.count(anchor) != 1:
            raise ValueError(f"Expected glyph dispatch near {anchor!r}")
        text = text.replace(anchor, replacement)
    source.write_text(text, encoding="utf-8")
