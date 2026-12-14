"""Batch coordinate packing and reuse validated local drawing branches."""

import hashlib
import re
from pathlib import Path

HEADER = '#include "kma_switch_arm9_quad.h"\n'
CORNERS = (
    (0x0203E21E, 16, 4, 0x0203E23A, "a5432156bf7f1dfe191c109870293f0c259b2fa449b19a5fc7c056a6768f9520"),
    (0x0203E244, 16, 12, 0x0203E25C, "cb67ddf8e0d7280b55b3ba96759acc147e357d4ac7e6e7647954b700db6d9fa7"),
    (0x0203E264, 8, 12, 0x0203E27C, "314e99d735b4d6f72070fd31e6b5db4acc9446c89077b1b4c86e844956bef5c2"),
    (0x0203E282, 8, 4, 0x0203E29A, "430ff39da1dcd6b0538f944feb69892aed8176780badc9bdf5bf2845244fe656"),
)


def _branches(match: re.Match) -> str:
    fn, body = match[1], match[0]
    for pc, dest in re.findall(r"NdsLinkSlot _lnk_(\w+)_b = \{0, 0u, 0x([A-F0-9]+)u,", body):
        target = int(dest, 16)
        if not (target & 1) or f"\nL_{target - 1:08X}:" not in body:
            continue
        slot = f"_lnk_{pc}_b"
        branch = f"runtime_link_branch(&{slot});"
        if body.count(branch) != 1:
            raise ValueError(f"Unexpected drawing branch at {pc}")
        local = f"if (kma_arm9_local_branch(&{slot}, {fn})) goto L_{target - 1:08X};"
        body = body.replace(branch, local + "\n          " + branch)
    return body


def stage_arm9_quad(banks: Path) -> None:
    header = (Path(__file__).resolve().parents[1] / "runtime/switch/arm9_quad.h").read_bytes()
    dest = banks / "kma_switch_arm9_quad.h"
    if not dest.exists() or dest.read_bytes() != header:
        dest.write_bytes(header)
    path = banks / "kma_arm9_boot_05.c"
    text = path.read_text(encoding="utf-8")
    if HEADER in text:
        return
    for pc, v, u, end, digest in CORNERS:
        label = f"L_{pc:08X}:\n"
        start = text.index(label)
        body = text[start:text.index(f"L_{end:08X}:\n", start)]
        if hashlib.sha256(body.encode()).hexdigest() != digest:
            raise ValueError(f"Unexpected generated corner at {pc:08X}")
        packed = " + ".join(f"NDS_ARM9_CODE_K(0x{i:08X}u, 1)" for i in range(pc + 4, end, 2))
        poll = "    if (runtime_should_yield()) return;\n"
        hook = (f"    if (kma_quad_corner(0x{pc:08X}u, {v}u, {u}u, 0x{end:08X}u, {packed})) "
                f"goto L_{end:08X};\n")
        text = text.replace(body, body.replace(poll, poll + hook, 1))
    text = re.sub(r"void (kma_arm9_boot_tfunc_0203[C-F][A-F0-9]{3})\(void\) \{.*?\n}",
                  _branches, text, flags=re.S)
    if "if (kma_arm9_local_branch(" not in text:
        raise ValueError("No matching draw routines")
    include = '#include "runtime_arm.h"\n'
    decl = "extern int kma_arm9_local_branch(NdsLinkSlot*, void (*)(void));\n"
    path.write_text(text.replace(include, include + HEADER + decl, 1), encoding="utf-8")
