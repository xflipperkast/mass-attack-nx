"""Fuse straight-line Thumb loads and their dependent arithmetic on Switch."""

import re
from pathlib import Path

from switch_arm9_alu import LABEL, THUMB_BANKS, _pure

INCLUDE = '#include "kma_switch_arm9_span.h"\n'
WIDTH = {"ldr": 4, "ldrh": 2, "ldrb": 1}
LOAD = re.compile(r"    /\* (\w{8})  \w{8} T (ldr[hb]?) r([0-7]),\[r(\d+)(?:,#(0x\w+)|,\+r([0-7]))?\] \*/\n")


def _read(pc: str, text: str) -> str | None:
    m = LOAD.match(text)
    if not m or m[1] != pc:
        return None
    _, op, dest, base, imm, rm = m.groups()
    width = WIDTH[op]
    base_expr = f"g_cpu.R[{base}]" if base != "15" else f"0x{int(pc, 16) + 4:08X}u & ~3u"
    offset = f"0x{int(imm or '0', 16):08X}u" if rm is None else f"_morm_{pc}"
    reg = "" if rm is None else f"    uint32_t _morm_{pc} = g_cpu.R[{rm}];\n"
    # Match the generated instruction itself as well as its disassembly.
    # In particular reject additional hooks, writeback and signed variants.
    after = f"{int(pc, 16) + 2:08X}"
    body = text[m.end():].removesuffix(
        f"    /* coalesced fall-through to 0x{after} */\n    goto L_{after};\n")
    expected = f"""    g_cpu.R[15] = 0x{pc}u;
    if (runtime_should_yield()) return;
    ++g_insn_count[g_nds_active];
    if (g_insn_hook_armed) runtime_insn_slow();
    uint32_t _cyc_{pc} = 1u;
    uint32_t _code_{pc} = nds_code_numc(0x{pc}u, NDS_ARM9_CODE_K(0x{pc}u, 1));
    uint32_t _data_{pc} = 0u;
    uint32_t _int_{pc} = 0u;
    _cyc_{pc} = 2u;
    _int_{pc} = 0u;
    uint32_t _base_{pc} = {base_expr};
    uint32_t _off_{pc};
{reg}    _off_{pc} = {offset};
    uint32_t _ea_{pc} = _base_{pc} + _off_{pc};
    uint32_t _post_{pc} = _base_{pc} + _off_{pc};
    {{ uint32_t _m = runtime_mem_cycles(_ea_{pc}, {width}u, 0u); _cyc_{pc} += _m; _data_{pc} += _m; }}
    uint32_t _v_{pc};
"""
    read = {
        1: "_v_P = bus_read_u8(_ea_P);",
        2: "{ uint32_t _h = bus_read_u16(_ea_P & ~1u); if (_ea_P & 1u) _v_P = ((_h >> 8) | (_h << 24)); else _v_P = _h; }",
        4: "{ uint32_t _w = bus_read_u32(_ea_P & ~3u); uint32_t _rot = (_ea_P & 3u) * 8u; _v_P = (_rot == 0u) ? _w : ((_w >> _rot) | (_w << (32u - _rot))); }",
    }[width].replace("_P", "_" + pc)
    expected += f"""    {read}
    g_cpu.R[{dest}] = _v_{pc};
    g_cpu.R[15] = 0x{after}u;
    runtime_tick(g_nds_active == NDS_ARM9 ? arm9_cycle_combine(_code_{pc}, _data_{pc}, _int_{pc}, 1u) : arm7_cycle_combine(_cyc_{pc}, _data_{pc}, 1u, (_int_{pc} != 0u)));
    if (runtime_unwinding()) return;
"""
    if expected != body:
        return None
    add = f"g_cpu.R[{rm}]" if rm else offset
    return (f"    if (!kma_span_load(({base_expr}) + {add}, {width}u, "
            f"NDS_ARM9_CODE_K(0x{pc}u, 1), &_ticks, &g_cpu.R[{dest}])) break;\n")


def spans(text: str):
    labels = list(LABEL.finditer(text))
    run = []
    for label, following in zip(labels, labels[1:]):
        pc = label[1]
        addr = int(pc, 16)
        body = text[label.end():following.start()]
        load = alu = None
        if (int(following[1], 16) == addr + 2 and
                not 0x020273D4 <= addr < 0x02027494 and
                not 0x0203E21E <= addr < 0x0203E29A):
            load = _read(pc, body)
            if run and not load:
                # The earlier ALU pass retains the exact original block.
                if body.startswith("    if (kma_alu_begin("):
                    body = body.partition("    }\n")[2]
                alu = _pure(pc, body)
        if load or alu:
            run.append((label, load, alu))
            if len(run) < 12:
                continue
        if len(run) >= 4:
            yield run
        run = []


def _emit(run) -> str:
    start = run[0][0][1]
    end = int(start, 16) + 2 * len(run)
    packed = " + ".join(f"NDS_ARM9_CODE_K(0x{m[1]}u, 1)" for m, _, alu in run if alu) or "0u"
    expr = "".join(load or alu for _, load, alu in run)
    # Loads can depend on earlier results. Keep outputs in local scalars
    # until all addresses and the complete guest cycle charge are proven.
    regs = sorted(set(re.findall(r"g_cpu\.R\[(\d+)\]", expr)), key=int)
    read = write = ""
    for index in regs:
        reg = f"g_cpu.R[{index}]"
        local = f"_span_r{index}"
        read += f"        uint32_t {local} = {reg};\n"
        if reg + " = " in expr or "&" + reg + "))" in expr:
            write += f"        {reg} = {local};\n"
        expr = expr.replace(reg, local)
    return f"""    if (kma_span_ready(0x{start}u)) {{
        const uint32_t _flags = g_cpu.cpsr, _last = g_last_data_addr[NDS_ARM9];
        do {{
{read}        uint32_t _ticks = (({packed}) >> g_arm9_code_class_shift) & 255u;
{expr}        if (_ticks >= g_nds_fast_limit - g_runtime_cycles) break;
{write}        g_insn_count[NDS_ARM9] += {len(run)}u;
        g_runtime_cycles += _ticks;
        g_last_code_pc[NDS_ARM9] = 0x{end - 2:08X}u;
        g_cpu.R[15] = 0x{end:08X}u;
        goto L_{end:08X};
        }} while (0);
        g_cpu.cpsr = _flags;
        g_last_data_addr[NDS_ARM9] = _last;
    }}
"""


def stage_arm9_span(banks: Path) -> None:
    helper = (Path(__file__).resolve().parents[1] / "runtime/switch/arm9_span.h").read_bytes()
    target = banks / "kma_switch_arm9_span.h"
    if not target.exists() or target.read_bytes() != helper:
        target.write_bytes(helper)
    for suffix in THUMB_BANKS:
        path = banks / f"kma_arm9_boot_{suffix}.c"
        text = path.read_text(encoding="utf-8")
        if INCLUDE in text:
            continue
        pieces, pos = [], 0
        for run in spans(text):
            start = run[0][0].end()
            pieces.extend([text[pos:start], _emit(run)])
            pos = start
        anchor = '#include "runtime_arm.h"\n'
        if not pos or text.count(anchor) != 1:
            raise ValueError(f"Unexpected ARM9 load sequences in {path.name}")
        path.write_text(("".join(pieces) + text[pos:]).replace(anchor, anchor + INCLUDE),
                        encoding="utf-8")
