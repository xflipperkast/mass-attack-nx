"""Handle the ARM9 card read loop immediately after the preview wait."""

from pathlib import Path


def stage_card_slice(runner: Path) -> None:
    src = runner / "src"
    header = src / "kma_card_slice.h"
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/card_slice.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    scheduler = src / "scheduler.cpp"
    text = scheduler.read_text(encoding="utf-8")
    marker = '#include "kma_card_slice.h"'
    if marker in text:
        return
    before = '#include "kma_preview.h"'
    start = '        ++g_nds_dispatch_stats[cpu & 1].resume_dispatch;'
    end = '            runtime_dispatch(pc | t);'
    if any(text.count(item) != 1 for item in (before, start, end)):
        raise ValueError("Unexpected scheduler after staging the preview wait")
    text = text.replace(before, before + '\n' + marker + """
extern "C" {
__attribute__((used, externally_visible)) uint64_t g_kma_card_slices = 0;
}""")
    a, b = text.index(start), text.index(end) + len(end)
    original = '\n'.join('    ' + line if line.startswith(' ') else line
                         for line in text[a:b].splitlines())
    text = text[:a] + """        if (pc - 0x020433D0u < 32u && cpu == 0 && !g_nds_force_tier3 &&
            entry == KmaSliceState::Run && g_nds_fast_limit == cap && kma_card_slice()) {
            ++g_kma_card_slices;
        } else {
""" + original + """
        }""" + text[b:]
    scheduler.write_text(text, encoding="utf-8")
