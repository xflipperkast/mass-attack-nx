"""Install the Switch ARM9 bounded index lookup in the USA overlay bank."""

from pathlib import Path


def stage_arm9_math(banks: Path) -> None:
    shard = banks / "kma_arm9_ov00_01.c"
    text = shard.read_text(encoding="utf-8")
    include = '#include "kma_switch_arm9_math.h"\n'
    if include not in text:
        anchor = '#include "runtime_arm.h"\n'
        start = "L_02185CC8:\n"
        end = "L_02185CD8:\n"
        if any(text.count(item) != 1 for item in (anchor, start, end)):
            raise ValueError("Unexpected USA overlay index lookup")
        text = text.replace(anchor, anchor + include)
        text = text.replace(start, start + "    if (kma_try_index_lookup()) goto L_02185CD8;\n")
        shard.write_text(text, encoding="utf-8")
    helper = (Path(__file__).resolve().parents[1] / "runtime/switch/arm9_math.h").read_bytes()
    installed = banks / "kma_switch_arm9_math.h"
    if not installed.is_file() or installed.read_bytes() != helper:
        installed.write_bytes(helper)
