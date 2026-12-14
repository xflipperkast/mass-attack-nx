"""Coalesce contiguous Thumb stack transfers in the menu's generated ARM9 banks."""

import re
from pathlib import Path

HEADER = '#include "kma_switch_arm9_stack.h"\n'
SITE = re.compile(
    r"    /\* (?P<pc>[A-F0-9]{8})  [a-f0-9]{8} T (?P<op>ldm|stm) r13!,"
    r"\{(?P<regs>r\d+(?:,r\d+)+)\} \*/\n"
    r"(?P<head>(?:(?!^L_).)*?    uint32_t _fb_(?P=pc) = [^;]*;\n)"
    r"(?P<body>(?:(?!^L_).)*?)(?=    g_cpu.R\[13\] = _fb_(?P=pc);)", re.S | re.M)


def _transfer(m: re.Match) -> str:
    pc = m["pc"]
    pop = m["op"] == "ldm"
    regs = [int(r[1:]) for r in m["regs"].split(",")]
    extra = regs[-1] == (15 if pop else 14)
    count = len(regs) - int(extra)
    first = regs[0]
    if first + count > 8 or regs[:count] != list(range(first, first + count)):
        return m[0]
    # Pin every access and its timing. A changed emitter must never cause us
    # to skip another effect between the first and last word of the transfer.
    code = []
    for i, reg in enumerate(regs):
        code.append(f"    {{ uint32_t _m = runtime_mem_cycles(_a_{pc} & ~3u, 4u, {int(i > 0)}u); "
                    f"_cyc_{pc} += _m; _data_{pc} += _m; }}\n")
        if pop:
            dest = f"uint32_t _pc_{pc}" if reg == 15 else f"g_cpu.R[{reg}]"
            code.append(f"    {dest} = bus_read_u32(_a_{pc} & ~3u);\n")
            if reg == 15:
                code.append(f"    g_cpu.R[15] = _pc_{pc} & ~1u;\n"
                            f"    if (_pc_{pc} & 1u) g_cpu.cpsr |= CPSR_T_BIT; else g_cpu.cpsr &= ~CPSR_T_BIT;\n")
        else:
            code.append(f"    runtime_trace_event(RUNTIME_TRACE_MEM_WRITE, 0x{pc}u, _a_{pc} & ~3u, g_cpu.R[{reg}], 4u);\n"
                        f"    bus_write_u32(_a_{pc} & ~3u, g_cpu.R[{reg}]);\n")
        code.append(f"    _a_{pc} += 4u;\n")
    if "".join(code) != m["body"]:
        raise ValueError(f"Unexpected Thumb stack transfer at {pc}")
    head = m[0][:m.start("body") - m.start()]
    body = m["body"]
    pc_arg = "NULL"
    tail = ""
    if pop and extra:
        head += f"    uint32_t _pc_{pc};\n"
        pc_arg = f"&_pc_{pc}"
        tail = code[-2]
        body = body.replace(f"uint32_t _pc_{pc} =", f"_pc_{pc} =").replace(tail, "")
    return (head + "#ifdef KMA_STACK_ENABLED\n"
            f"    if (!kma_stack_transfer(_a_{pc}, {first}u, {count}u, {int(extra)}, {int(pop)}, "
            f"&_data_{pc}, {pc_arg}))\n#endif\n    {{\n" + body + "    }\n" + tail)


def patch_stack(text: str) -> str:
    if HEADER in text:
        return text
    anchor = '#include "runtime_arm.h"\n'
    patched = SITE.sub(_transfer, text)
    if patched == text or text.count(anchor) != 1:
        raise ValueError("Missing ARM9 stack transfers")
    return patched.replace(anchor, anchor + HEADER + "#define KMA_STACK_ENABLED 1\n")


def stage_arm9_stack(banks: Path) -> None:
    header = (Path(__file__).resolve().parents[1] / "runtime/switch/arm9_stack.h").read_bytes()
    target = banks / "kma_switch_arm9_stack.h"
    if not target.exists() or target.read_bytes() != header:
        target.write_bytes(header)
    for bank in ("03", "05", "06"):
        path = banks / f"kma_arm9_boot_{bank}.c"
        original = path.read_text(encoding="utf-8")
        text = patch_stack(original)
        if text != original:
            path.write_text(text, encoding="utf-8")
