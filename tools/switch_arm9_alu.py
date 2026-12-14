"""Fold register-only Thumb runs in the ARM9 menu and drawing banks."""

import re
from pathlib import Path

LABEL = re.compile(r"^L_([0-9A-F]{8}):\n", re.M)
# The SDK banks 06/07 showed no repeatable gain on the Select File screen.
THUMB_BANKS = ("03", "05")
INCLUDE = '#include "kma_switch_arm9_alu.h"\n'
OPS = {"movs", "adds", "subs", "orrs", "ands", "eors", "cmps", "bics", "mov", "add", "sub"}
CALLS = {"arm_set_nz", "arm_set_nzc_logic", "arm_set_nzcv_add", "arm_set_nzcv_sub", "cpsr_c"}


def _pure(pc: str, text: str) -> str | None:
    op = re.match(r"    /\* " + pc + r"  [0-9a-f]{8} T (\w+) ", text)
    if not op or op[1] not in OPS:
        return None
    end = int(pc, 16) + 2
    prefix = f"""    g_cpu.R[15] = 0x{pc}u;
    if (runtime_should_yield()) return;
    ++g_insn_count[g_nds_active];
    if (g_insn_hook_armed) runtime_insn_slow();
    uint32_t _cyc_{pc} = 1u;
    uint32_t _code_{pc} = nds_code_numc(0x{pc}u, NDS_ARM9_CODE_K(0x{pc}u, 1));
    uint32_t _data_{pc} = 0u;
    uint32_t _int_{pc} = 0u;
    _cyc_{pc} = 1u;
    _int_{pc} = 0u;
"""
    suffix = f"""    g_cpu.R[15] = 0x{end:08X}u;
    runtime_tick(g_nds_active == NDS_ARM9 ? arm9_cycle_combine(_code_{pc}, _data_{pc}, _int_{pc}, 0u) : arm7_cycle_combine(_cyc_{pc}, _data_{pc}, 0u, (_int_{pc} != 0u)));
    if (runtime_unwinding()) return;
"""
    body = text.partition("\n")[2].removesuffix(
        f"    /* coalesced fall-through to 0x{end:08X} */\n    goto L_{end:08X};\n")
    if not body.startswith(prefix) or not body.endswith(suffix):
        return None
    expr = body[len(prefix):-len(suffix)]
    if ("R[15]" in expr or "{" in expr or "}" in expr or
            re.search(r"\b(?:goto|return|volatile|_cyc_|_code_|_int_|_data_)", expr) or
            set(re.findall(r"\b(\w+)\s*\(", expr)) - CALLS):
        return None
    return expr.replace("arm_set_", "kma_set_")


def groups(text: str):
    labels = list(LABEL.finditer(text))
    run = []
    for label, following in zip(labels, labels[1:]):
        pc = int(label[1], 16)
        expr = _pure(label[1], text[label.end():following.start()])
        if expr and int(following[1], 16) == pc + 2:
            run.append((label, expr))
            # At most eight word fetches. Their summed costs fit in
            # each packed byte even for uncached main RAM (8 * 18).
            if len(run) < 16:
                continue
        if len(run) >= 3:
            yield run
        run = []


def fuse(text: str) -> str:
    if INCLUDE in text:
        return text
    pieces = []
    pos = 0
    for run in groups(text):
        first = run[0][0]
        end = int(run[-1][0][1], 16) + 2
        ticks = " + ".join(f"NDS_ARM9_CODE_K(0x{m[1]}u, 1)" for m, _ in run)
        pieces.append(text[pos:first.end()])
        pieces.append(f"    if (kma_alu_begin(0x{first[1]}u, {len(run)}u, {ticks})) {{\n")
        pieces.extend(expr for _, expr in run)
        pieces.append(f"        goto L_{end:08X};\n    }}\n")
        pos = first.end()
    anchor = '#include "runtime_arm.h"\n'
    if not pos or text.count(anchor) != 1:
        raise ValueError("Missing ARM9 register sequences in generated bank")
    return ("".join(pieces) + text[pos:]).replace(anchor, anchor + INCLUDE)


def stage_arm9_alu(banks: Path) -> None:
    header = (Path(__file__).resolve().parents[1] / "runtime/switch/arm9_alu.h").read_bytes()
    target = banks / "kma_switch_arm9_alu.h"
    if not target.exists() or target.read_bytes() != header:
        target.write_bytes(header)
    for bank in THUMB_BANKS:
        path = banks / f"kma_arm9_boot_{bank}.c"
        original = path.read_text(encoding="utf-8")
        text = fuse(original)
        if text != original:
            path.write_text(text, encoding="utf-8")
