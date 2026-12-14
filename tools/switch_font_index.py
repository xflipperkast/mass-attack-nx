"""Install the Thumb font tile index shortcut after the glyph deadline hook."""

from pathlib import Path


def stage_font_index(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    header = source.with_name("kma_font_index.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/font_index.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    if '#include "kma_font_index.h"' in text:
        return
    edits = (
        ('#include "kma_glyph.h"', '''#include "kma_glyph.h"
extern "C" void kma_arm9_boot_tfunc_0203F508(void);
extern "C" { __attribute__((used, externally_visible)) uint64_t g_kma_index_counts[3] = {}; }
#include "kma_font_index.h"'''),
        ("            const bool preview_returned =", """            if ((pc == 0x0203F54Cu || pc == 0x0203F562u) && thumb &&
                guard_scope.ready == kma_arm9_boot_tfunc_0203F508 &&
                kma_font_index(guard_scope.active)) {
                if (g_last_code_pc[0] == 0x0203F5ECu) return;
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
