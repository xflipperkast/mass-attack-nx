"""Specialize the Switch SPU's ARM7 RAM refills and ADPCM decoder."""
from pathlib import Path

INCLUDE = '#include "kma_switch_arm7_local.h"\n'
REFILL = """        if (kma_spu_refill(src + source_offset, burst, fifo.data(), fifo_write)) {
            source_offset += burst;
            fifo_write = (fifo_write + burst) & 0x1Fu;
            fifo_level += burst;
            return;
        }
"""
OLD_DELTA = """            const uint16_t step = kAdpcmStep[adpcm_index];
            uint16_t diff = step >> 3;
            if (adpcm_byte & 1u) diff += step >> 2;
            if (adpcm_byte & 2u) diff += step >> 1;
            if (adpcm_byte & 4u) diff += step;
"""
NEW_DELTA = """            const auto delta = kKmaAdpcm[adpcm_index][adpcm_byte & 7u];
            const uint16_t diff = delta.magnitude;
"""
OLD_INDEX = """            adpcm_index += kAdpcmIndex[adpcm_byte & 7u];
            adpcm_index = std::clamp(adpcm_index, 0, 88);
"""
NEW_INDEX = """            adpcm_index = delta.next;
"""
PAN = "            if (!(g_channel[i].cnt & 0x80000000u)) continue;\n"


def stage_arm7_local(banks: Path, runner: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "runtime/switch/arm7_local.h"
    header = runner / "src/kma_switch_arm7_local.h"
    if not header.exists() or header.read_bytes() != source.read_bytes():
        header.write_bytes(source.read_bytes())
    path = runner / "src/spu.cpp"
    text = path.read_text(encoding="utf-8")
    if INCLUDE in text:
        return
    loop = "        for (uint32_t i = 0; i < burst; i += 4) {\n"
    sample = "            const int32_t sample = g_channel[i].run();\n"
    for old, new in (("struct Channel {\n", INCLUDE + "\nstruct Channel {\n"),
                     (loop, REFILL + loop), (OLD_DELTA, NEW_DELTA), (OLD_INDEX, NEW_INDEX),
                     (sample, PAN + sample)):
        if text.count(old) != 1:
            raise ValueError(f"Unexpected Switch SPU routine near {old!r}")
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
