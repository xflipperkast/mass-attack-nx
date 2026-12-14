"""Install bounded SDK copy and fill loops in the Switch ARM9 bank."""

from pathlib import Path


LOOPS = (
    ("02049510", "0204951C", "str r1,[r0],#0x4"),
    ("02049688", "020496A0", "ldrh r12,[r0],#0x2"),
    ("020496D4", "020496E4", "ldrh r3,[r0],#0x2"),
    ("02049718", "02049728", "ldr r3,[r0],#0x4"),
    ("02049458", "02049464", "stmlt r1!,{r0,r2,r3,r4,r5,r6,r7,r8}"),
)


def stage_arm9_service(banks: Path) -> None:
    shard = banks / "kma_arm9_boot_06.c"
    original = text = shard.read_text(encoding="utf-8")
    include = '#include "kma_switch_arm9_service.h"\n'
    anchor = '#include "runtime_arm.h"\n'
    if include not in text:
        if text.count(anchor) != 1:
            raise ValueError("Missing ARM9 runtime header")
        text = text.replace(anchor, anchor + include)
    for pc, end, instruction in LOOPS:
        label = f"L_{pc}:\n"
        call = f"    if (kma_sdk_transfer(0x{pc}u)) goto L_{end};\n"
        if label + call in text:
            continue
        start = text.index(label)
        stop = text.index(f"\nL_{end}:", start)
        body = text[start:stop]
        if (f"A {instruction} */" not in body or
                f"arm9_refill_cycles(0x{pc}u)" not in body or text.count(label) != 1):
            raise ValueError(f"Unexpected ARM9 SDK loop at {pc}")
        text = text.replace(label, label + call)
    if text != original:
        shard.write_text(text, encoding="utf-8")
    source = Path(__file__).resolve().parents[1] / "runtime/switch/arm9_service.h"
    target = banks / "kma_switch_arm9_service.h"
    if not target.is_file() or source.read_bytes() != target.read_bytes():
        target.write_bytes(source.read_bytes())
