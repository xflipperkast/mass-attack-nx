"""Inline bounded ARM7 IRQ service calls and word fills."""
from pathlib import Path
import re

INCLUDE = '#include "kma_switch_arm7_span.h"\n'
CALL = re.compile(
    r"    \{ static NdsLinkSlot _lnk_(?P<pc>037F[0-9A-F]{4})_c = "
    r"\{0, 0u, 0x(?P<target>037FE58C|037FE5A0)u, 0\};\n"
    r"      runtime_link_call\(&_lnk_(?P=pc)_c\); \}")
FILL = {"037FE80C": "false", "037FE8E0": "true"}


def _call(m: re.Match) -> str:
    ret = f"{int(m['pc'], 16) + 4:08X}"
    restore = "true" if m["target"] == "037FE5A0" else "false"
    start = m.string.rfind(f"L_{m['pc']}:\n", 0, m.start())
    code = m.string[start:m.start()]
    if (f"A bl 0x{m['target'].lower()} */" not in code or
            f"runtime_call_push_return(0x{ret}u);" not in code):
        raise ValueError(f"Unexpected IRQ call at {m['pc']}")
    return f"    if (!kma_arm7_call_irq({restore}, 0x{ret}u))\n" + m[0]


def _signature(dispatch: str, pc: str, name: str, size: int) -> str:
    match = re.search(r"\{0x" + pc + "u, " + str(size) + r"u, (\w+_bytes),", dispatch)
    if not match:
        raise ValueError(f"Missing IRQ signature for {pc}")
    start = dispatch.index(f"uint8_t {match[1]}[] = {{")
    ops = re.findall(r"0x[0-9A-Fa-f]{2}u", dispatch[start:dispatch.index("};", start)])
    if len(ops) != size:
        raise ValueError(f"Unexpected IRQ signature size at {pc}")
    return f"static const uint8_t kma_irq_{name}[] = {{" + ", ".join(ops) + "};"


def stage_arm7_span(banks: Path) -> None:
    dispatch = (banks / "kma_arm7_runtime_037f7d1c_dispatch.c").read_text(encoding="utf-8")
    signatures = (_signature(dispatch, "037FE58C", "disable", 20) + "\n" +
                  _signature(dispatch, "037FE5A0", "restore", 24))
    src = Path(__file__).resolve().parents[1] / "runtime/switch/arm7_span.h"
    header = src.read_text(encoding="utf-8").replace("// Generated IRQ signatures", signatures)
    dest = banks / "kma_switch_arm7_span.h"
    if not dest.is_file() or dest.read_text(encoding="utf-8") != header:
        dest.write_text(header, encoding="utf-8")
    for shard in ("00", "01"):
        path = banks / f"kma_arm7_runtime_037f7d1c_{shard}.c"
        text = path.read_text(encoding="utf-8")
        if INCLUDE in text:
            continue
        text, count = CALL.subn(_call, text)
        anchor = '#include "runtime_arm.h"\n'
        # Shard 01 already inlines its same-shard IRQ calls.
        if (shard == "00" and not count) or text.count(anchor) != 1:
            raise ValueError(f"Unexpected IRQ service sites in {path}")
        if shard == "01":
            for pc, post in FILL.items():
                poll = f"    g_cpu.R[15] = 0x{pc}u;\n    if (runtime_should_yield()) return;\n"
                if text.count(poll) != 1:
                    raise ValueError(f"Unexpected fill loop at {pc}")
                text = text.replace(poll, poll + f"    kma_arm7_fill_span({post});\n")
        path.write_text(text.replace(anchor, anchor + INCLUDE), encoding="utf-8")
