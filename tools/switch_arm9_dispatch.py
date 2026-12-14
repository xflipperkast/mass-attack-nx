"""Use the current generated Thumb body for validated local branch hits."""

from pathlib import Path
import re


# Frequent Stage 1 dispatch targets in performance-stock-itcm.jsonl.
SITES = {
    "kma_arm9_boot_03.c": (
        ("020273D4", "02027410", "02027426"),
        ("020273D4", "0202741E", "02027426"),
        ("02027478", "02027490", "0202747E"),
    ),
    "kma_arm9_ov00_01.c": (
        ("02185BD2", "02185BFC", "02185C02"),
        ("02185BD2", "02185C0E", "02185BF6"),
    ),
}


def _patch_bank(shard: Path) -> None:
    original = text = shard.read_text(encoding="utf-8")
    declaration = "extern int kma_arm9_local_branch(NdsLinkSlot*, void (*)(void));\n"
    include = '#include "runtime_arm.h"\n'
    if declaration not in text:
        if text.count(include) != 1:
            raise ValueError(f"Missing runtime header in {shard}")
        text = text.replace(include, include + declaration)
    for entry, pc, target in SITES[shard.name]:
        fn = f"{shard.stem.rsplit('_', 1)[0]}_tfunc_{entry}"
        start = text.index(f"void {fn}(void) {{")
        stop = text.index("\n}", start)
        body = text[start:stop]
        slot = f"_lnk_{pc}_b"
        tagged = int(target, 16) | 1
        init = f"static NdsLinkSlot {slot} = {{0, 0u, 0x{tagged:08X}u, 0}};"
        call = f"runtime_link_branch(&{slot});"
        if (body.count(init) != 1 or body.count(call) != 1 or
                f"\nL_{target}:" not in body):
            raise ValueError(f"Changed ARM9 branch at {pc}")
        local = f"if (kma_arm9_local_branch(&{slot}, {fn})) goto L_{target};"
        if local not in body:
            body = re.sub(rf"^( +){re.escape(call)}", rf"\1{local}\n\1{call}",
                          body, flags=re.MULTILINE)
            if body.count(local) != 1:
                raise ValueError(f"Changed link dispatch at {pc}")
            text = text[:start] + body + text[stop:]
    if text != original:
        shard.write_text(text, encoding="utf-8")


def stage_arm9_dispatch(banks: Path, runtime: Path) -> None:
    original = runtime.read_text(encoding="utf-8")
    anchor = 'extern "C" void runtime_link_branch(NdsLinkSlot* slot) {'
    include = '#include "kma_arm9_dispatch.h"\n'
    if original.count(anchor) != 1:
        raise ValueError("Pinned runtime_link_branch changed")
    for name in SITES:
        _patch_bank(banks / name)
    helper = Path(__file__).resolve().parents[1] / "runtime/switch/arm9_dispatch.h"
    installed = runtime.with_name("kma_arm9_dispatch.h")
    if not installed.exists() or installed.read_bytes() != helper.read_bytes():
        installed.write_bytes(helper.read_bytes())
    if include not in original:
        runtime.write_text(original.replace(anchor, include + anchor), encoding="utf-8")
