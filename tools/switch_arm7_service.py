"""Install bounded ARM7 SDK operations in the USA WRAM bank."""
from pathlib import Path


def _stage_bank(shard: Path, *, tracks: bool) -> None:
    original = text = shard.read_text(encoding="utf-8")
    edits = (
        ('#include "runtime_arm.h"\n', '#include "kma_switch_arm7_service.h"\n'),
        ("L_037FE820:\n", "    kma_arm7_copy_words();\n"),
        ("L_03800610:\n", """    switch (kma_arm7_track()) {
        case 0x03800622u: goto L_03800622;
        case 0x0380062Au: goto L_0380062A;
    }
"""),
    )
    for anchor, addition in (edits if tracks else edits[:2]):
        if text.count(anchor) != 1:
            raise ValueError(f"Unexpected ARM7 service bank near {anchor!r}")
        if addition.startswith("#include") and addition in text:
            continue
        # A reused bank may already run the copy immediately after its
        # first poll, so it can use the freshly published deadline.
        if anchor == "L_037FE820:\n" and addition in text[text.index(anchor):text.index("L_037FE824:\n")]:
            continue
        if anchor + addition not in text:
            text = text.replace(anchor, anchor + addition)
    if text != original:
        shard.write_text(text, encoding="utf-8")


def stage_arm7_service(banks: Path) -> None:
    # The main and runtime banks both register this copy loop. The
    # sound track lookup is only present in the relocated WRAM bank.
    _stage_bank(banks / "kma_arm7_main_03.c", tracks=False)
    _stage_bank(banks / "kma_arm7_runtime_037f7d1c_01.c", tracks=True)
    source = Path(__file__).resolve().parents[1] / "runtime/switch/arm7_service.h"
    dest = banks / "kma_switch_arm7_service.h"
    if not dest.exists() or dest.read_bytes() != source.read_bytes():
        dest.write_bytes(source.read_bytes())
