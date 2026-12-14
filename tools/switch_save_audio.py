"""Batch the ARM7 callback scan and privileged IRQ-mask operations."""

from pathlib import Path
import re


MASK = "    kma_arm7_skip_empty_callbacks();\n"
IRQ_DISABLE = "    if (kma_arm7_irq_mask(false)) goto L_037FE59C;\n"
IRQ_RESTORE = "    if (kma_arm7_irq_mask(true)) goto L_037FE5B4;\n"


def _stage(shard: Path, sites: dict[str, str]) -> None:
    original = text = shard.read_text(encoding="utf-8")
    include = '#include "kma_switch_save_audio.h"\n'
    anchor = '#include "runtime_arm.h"\n'
    if include not in text:
        if text.count(anchor) != 1:
            raise ValueError(f"Missing ARM7 runtime header in {shard}")
        text = text.replace(anchor, anchor + include)
    for pc, call in sites.items():
        label = f"L_{pc}:\n"
        if text.count(label) != 1:
            raise ValueError(f"Unexpected ARM7 service at {pc} in {shard}")
        if label + call not in text:
            text = text.replace(label, label + call)
    if text != original:
        shard.write_text(text, encoding="utf-8")


def stage_save_audio(banks: Path, runner: Path) -> None:
    # The tail block has a different entry in the relocated bank. Read
    # its expected opcodes directly from the matching USA bank metadata.
    dispatch = (banks / "kma_arm7_main_dispatch.c").read_text(encoding="utf-8")
    match = re.search(r"\{0x037FBD1Cu, 24u, (\w+_bytes),", dispatch)
    if not match:
        raise ValueError("Missing ARM7 callback-loop validation")
    start = dispatch.index(f"uint8_t {match[1]}[] = {{")
    ops = re.findall(r"0x[0-9A-Fa-f]{2}u", dispatch[start:dispatch.index("};", start)])
    if len(ops) != 24:
        raise ValueError("Unexpected callback-loop validation size")
    tail = "static const uint8_t kma_callback_tail[] = {" + ", ".join(ops[:16]) + "};"
    header = (Path(__file__).resolve().parents[1] / "runtime/switch/save_audio.h").read_text(encoding="utf-8")
    header = header.replace("// Generated callback-tail opcodes", tail)
    dest = banks / "kma_switch_save_audio.h"
    if not dest.is_file() or dest.read_text(encoding="utf-8") != header:
        dest.write_text(header, encoding="utf-8")
    for name in ("main_02", "runtime_037f7d1c_00"):
        _stage(banks / f"kma_arm7_{name}.c", {"037FBCCC": MASK})
    for name in ("main_03", "runtime_037f7d1c_01"):
        _stage(banks / f"kma_arm7_{name}.c", {"037FE58C": IRQ_DISABLE, "037FE5A0": IRQ_RESTORE})
