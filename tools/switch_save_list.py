"""Batch the save menu's two empty-list paths in the USA ARM9 boot bank."""

from pathlib import Path


def stage_save_list(banks: Path) -> None:
    shard = banks / "kma_arm9_boot_03.c"
    original = text = shard.read_text(encoding="utf-8")
    include = '#include "kma_switch_save_list.h"\n'
    anchor = '#include "runtime_arm.h"\n'
    if include not in text:
        if text.count(anchor) != 1:
            raise ValueError("Unexpected boot bank header")
        text = text.replace(anchor, anchor + include)
    for pc, end, reset in (("020273F0", "0202740A", "false"), ("0202740C", "0202742C", "true")):
        label = f"L_{pc}:\n"
        fast = f"    if (kma_empty_list({reset})) goto L_{end};\n"
        if text.count(label) != 1 or text.count(f"L_{end}:\n") != 1:
            raise ValueError(f"Unexpected list function at {pc}")
        if label + fast not in text:
            text = text.replace(label, label + fast)
    if original != text:
        shard.write_text(text, encoding="utf-8")
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/save_list.h").read_bytes()
    dest = banks / "kma_switch_save_list.h"
    if not dest.exists() or dest.read_bytes() != data:
        dest.write_bytes(data)
