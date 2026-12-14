"""Specialize the guarded title glyph caller after the preview reader patch."""

from pathlib import Path

COUNTERS = 'extern "C" { __attribute__((used, externally_visible)) uint64_t g_kma_glyph_counts[2] = {}; }'


def stage_glyph_deadline(runner: Path) -> None:
    scheduler = runner / "src/scheduler.cpp"
    text = scheduler.read_text(encoding="utf-8")
    header = scheduler.with_name("kma_glyph_deadline.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/glyph_deadline.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    if '#include "kma_glyph_deadline.h"' not in text:
        if '#include "kma_preview.h"' not in text or 'void scheduler_init()' not in text:
            raise ValueError("Expected preview scheduler before glyph deadline")
        scheduler.write_text(text.rstrip() + '\n\n#include "kma_glyph_deadline.h"\n', encoding="utf-8")


def stage_glyph(runner: Path) -> None:
    source = runner / "src/runtime_arm.cpp"
    text = source.read_text(encoding="utf-8")
    header = source.with_name("kma_glyph.h")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/glyph.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    if '#include "kma_glyph.h"' in text:
        old = 'extern "C" { uint64_t g_kma_glyph_counts[2] = {}; }'
        if old in text:
            source.write_text(text.replace(old, COUNTERS), encoding="utf-8")
        return
    edits = (
        ('#include "kma_preview_bits.h"', '''#include "kma_preview_bits.h"
extern "C" void kma_arm9_boot_tfunc_0203F7C6(void);
''' + COUNTERS),
        ('#include "kma_dispatch_warm.h"', '#include "kma_dispatch_warm.h"\n#include "kma_glyph.h"'),
        ("                kma_preview_bits(pc, guard_scope.active.pages[0].cell);",
         """                ((pc == 0x020405E0u && g_cpu.R[14] == 0x0203F7D9u &&
                  kma_glyph(guard_scope)) ||
                 kma_preview_bits(pc, guard_scope.active.pages[0].cell));"""),
    )
    for anchor, replacement in edits:
        if text.count(anchor) != 1:
            raise ValueError(f"Expected stage_preview_bits before glyph loop near {anchor!r}")
        text = text.replace(anchor, replacement)
    source.write_text(text, encoding="utf-8")
