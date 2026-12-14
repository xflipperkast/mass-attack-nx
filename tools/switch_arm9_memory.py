"""Install the Switch native RAM fill into the USA ARM9 boot bank."""

from pathlib import Path


def stage_arm9_memory(banks: Path) -> None:
    shard = banks / "kma_arm9_boot_07.c"
    text = shard.read_text(encoding="utf-8")
    header = '#include "kma_switch_arm9_memory.h"\n'
    anchor = '#include "runtime_arm.h"\n'
    start = 'L_020548E8:\n'
    call = '    if (kma_arm9_fill_bytes()) goto L_020548F2;\n'
    if header not in text:
        if any(text.count(item) != 1 for item in (anchor, start, 'L_020548F2:\n',
                                                  '020548ea T strb r2,[r3]',
                                                  '020548f0 T bne 0x020548e8')):
            raise ValueError("Unexpected USA ARM9 RAM fill function")
        text = text.replace(anchor, anchor + header).replace(start, start + call)
        shard.write_text(text, encoding="utf-8")
    elif text.count(start + call) != 1:
        raise ValueError("Incomplete ARM9 memory patch")
    source = Path(__file__).resolve().parents[1] / "runtime/switch/arm9_memory.h"
    dest = banks / "kma_switch_arm9_memory.h"
    if not dest.exists() or dest.read_bytes() != source.read_bytes():
        dest.write_bytes(source.read_bytes())
