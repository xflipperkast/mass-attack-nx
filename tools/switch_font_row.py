"""Install the guarded 4bpp font row in the Switch dispatcher."""

from pathlib import Path


def stage_font_row(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    header = source.with_name("kma_font_row.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/font_row.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    old = """            if (pc == 0x0203F798u && thumb &&
                guard_scope.ready == kma_arm9_boot_tfunc_0203F648 &&"""
    hook = """            if (pc - 0x0203F798u <= 0x40u && thumb &&
                ((pc == 0x0203F798u && guard_scope.ready == kma_arm9_boot_tfunc_0203F648) ||
                 ((pc == 0x0203F7C8u || pc == 0x0203F7D0u || pc == 0x0203F7D8u) &&
                  guard_scope.ready == kma_arm9_boot_tfunc_0203F7C6)) &&"""
    if '#include "kma_font_row.h"' in text:
        original = text
        if old in text:
            text = text.replace(old, hook)
        elif text.count(hook) != 1:
            raise ValueError("Unexpected font row dispatch")
        prev = "kma_font_row(guard_scope.active)"
        if prev in text:
            text = text.replace(prev, "kma_font_rows(guard_scope.active)")
        if text.count("kma_font_rows(guard_scope.active)") != 1:
            raise ValueError("Unexpected font row call")
        if original != text:
            source.write_text(text, encoding="utf-8")
        return
    edits = (
        ('#include "kma_glyph.h"', '''#include "kma_glyph.h"
extern "C" void kma_arm9_boot_tfunc_0203F648(void);
extern "C" { __attribute__((used, externally_visible)) uint64_t g_kma_row_counts[3] = {}; }
#include "kma_font_row.h"'''),
        ("            const bool preview_returned =", hook + """
                kma_font_rows(guard_scope.active)) {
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
