"""Fold ARM7 WRAM register runs and coalesce stack bursts."""
from pathlib import Path
import re

from switch_arm9_alu import CALLS, LABEL, OPS
from switch_arm9_stack import SITE

SHARDS = ("00", "01", "02", "03")
INCLUDE = '#include "kma_switch_arm7_blocks.h"\n'
STACK = re.compile(SITE.pattern.replace(" T ", " [AT] "), SITE.flags)
PURE = OPS | {"and", "orr", "eor", "bic", "mvn", "mvns", "tsts", "cmns", "rsb", "rsbs"}


def _pure(pc: str, text: str, width: int) -> str | None:
    if width not in (2, 4) or not pc.startswith(("037F", "038")):
        return None
    mode = "T" if width == 2 else "A"
    if not text.startswith(f"    /* {pc}  {pc.lower()} {mode} "):
        return None
    comment, _, body = text.partition("\n")
    if comment.split()[4] not in PURE:
        return None
    end = int(pc, 16) + width
    prefix = f"""    g_cpu.R[15] = 0x{pc}u;
    if (runtime_should_yield()) return;
    ++g_insn_count[g_nds_active];
    if (g_insn_hook_armed) runtime_insn_slow();
    uint32_t _cyc_{pc} = 1u;
    uint32_t _code_{pc} = nds_code_numc(0x{pc}u, NDS_ARM9_CODE_K(0x{pc}u, {int(width == 2)}));
    uint32_t _data_{pc} = 0u;
    uint32_t _int_{pc} = 0u;
    _cyc_{pc} = 1u;
    _int_{pc} = 0u;
"""
    suffix = f"""    g_cpu.R[15] = 0x{end:08X}u;
    runtime_tick(g_nds_active == NDS_ARM9 ? arm9_cycle_combine(_code_{pc}, _data_{pc}, _int_{pc}, 0u) : arm7_cycle_combine(_cyc_{pc}, _data_{pc}, 0u, (_int_{pc} != 0u)));
    if (runtime_unwinding()) return;
"""
    body = body.removesuffix(f"    /* coalesced fall-through to 0x{end:08X} */\n    goto L_{end:08X};\n")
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
        width = int(following[1], 16) - int(label[1], 16)
        expr = _pure(label[1], text[label.end():following.start()], width)
        if run and (not expr or width != run[0][2] or len(run) == 16):
            if len(run) >= 3:
                yield run
            run = []
        if expr:
            run.append((label, expr, width))
    if len(run) >= 3:
        yield run


def _transfer(m: re.Match) -> str:
    pc = m["pc"]
    pop = m["op"] == "ldm"
    regs = [int(x[1:]) for x in m["regs"].split(",")]
    lr = regs[-1] == 14
    first, count = regs[0], len(regs) - int(lr)
    if first + count > 13 or regs[:count] != list(range(first, first + count)):
        return m[0]
    if not pop:
        start = m.string.rfind("/* 0x", 0, m.start())
        span = re.match(r"/\* 0x(\w+)  mode=\w+  end=0x(\w+)", m.string[start:start + 64])
        if not span or int(span[1], 16) >> 12 != (int(span[2], 16) - 1) >> 12:
            return m[0]
    # Verify the full ordered body before replacing any transfer. The
    # original stays available on alias, timing, tracing and guard fallbacks.
    expected = []
    for i, reg in enumerate(regs):
        expected.append(f"    {{ uint32_t _m = runtime_mem_cycles(_a_{pc} & ~3u, 4u, {int(i > 0)}u); "
                        f"_cyc_{pc} += _m; _data_{pc} += _m; }}\n")
        if pop:
            expected.append(f"    g_cpu.R[{reg}] = bus_read_u32(_a_{pc} & ~3u);\n")
        else:
            expected.append(f"    runtime_trace_event(RUNTIME_TRACE_MEM_WRITE, 0x{pc}u, _a_{pc} & ~3u, g_cpu.R[{reg}], 4u);\n"
                            f"    bus_write_u32(_a_{pc} & ~3u, g_cpu.R[{reg}]);\n")
        expected.append(f"    _a_{pc} += 4u;\n")
    if m["body"] != "".join(expected):
        raise ValueError(f"Unexpected stack body at {pc}")
    head = m[0][:m.start("body") - m.start()]
    return (head + "#ifdef KMA_ARM7_BLOCKS\n"
            f"    if (!kma_arm7_stack(_a_{pc}, {first}u, {count}u, {int(lr)}, {int(pop)}, "
            f"&_cyc_{pc}, &_data_{pc}))\n#endif\n    {{\n" + m["body"] + "    }\n")


def fuse(text: str) -> str:
    if INCLUDE in text:
        return text
    pieces, pos = [], 0
    for run in groups(text):
        first, _, width = run[0]
        end = int(run[-1][0][1], 16) + width
        pieces.append(text[pos:first.end()])
        pieces.append("#ifdef KMA_ARM7_BLOCKS\n"
                      f"    if (kma_arm7_alu(0x{first[1]}u, {len(run)}u, {width}u)) {{\n")
        pieces.extend(expr for _, expr, _ in run)
        pieces.append(f"        goto L_{end:08X};\n    }}\n#endif\n")
        pos = first.end()
    anchor = '#include "runtime_arm.h"\n'
    if not pos or text.count(anchor) != 1:
        raise ValueError("Missing relocated ARM7 instructions")
    result = STACK.sub(_transfer, "".join(pieces) + text[pos:])
    return result.replace(anchor, anchor + INCLUDE)


def stage_arm7_blocks(banks: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "runtime/switch"
    for header in ("arm7_blocks.h", "arm9_alu.h"):
        dest = banks / f"kma_switch_{header}"
        data = (source / header).read_bytes()
        if not dest.exists() or dest.read_bytes() != data:
            dest.write_bytes(data)
    for n in SHARDS:
        path = banks / f"kma_arm7_runtime_037f7d1c_{n}.c"
        original = path.read_text(encoding="utf-8")
        text = fuse(original)
        if text != original:
            path.write_text(text, encoding="utf-8")
