"""Install bounded ARM7 thread selection and SDK sound-channel scans."""
from pathlib import Path


HOOKS = {
    "037FC968": """    switch (kma_arm7_find_thread(true)) {
        case 0x037FC970u: goto L_037FC970;
        case 0x037FC980u: goto L_037FC980;
    }
""",
    "037FC96C": """    switch (kma_arm7_find_thread(false)) {
        case 0x037FC968u: goto L_037FC968;
        case 0x037FC970u: goto L_037FC970;
        case 0x037FC980u: goto L_037FC980;
    }
""",
    "037FF110": """    switch (kma_arm7_channel_status()) {
        case 0x037FF11Eu: goto L_037FF11E;
        case 0x037FF122u: goto L_037FF122;
    }
""",
    "037FF5CA": "    kma_arm7_skip_idle_channels(false);\n",
    "037FF6C2": "    kma_arm7_skip_idle_channels(true);\n",
}


def stage_arm7_bulk(banks: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "runtime/switch/arm7_bulk.h"
    header = banks / "kma_switch_arm7_bulk.h"
    if not header.exists() or header.read_bytes() != source.read_bytes():
        header.write_bytes(source.read_bytes())
    for shard, sites in (("00", ("037FC968", "037FC96C")),
                         ("01", ("037FF110", "037FF5CA", "037FF6C2"))):
        path = banks / f"kma_arm7_runtime_037f7d1c_{shard}.c"
        original = text = path.read_text(encoding="utf-8")
        additions = [('#include "runtime_arm.h"\n', '#include "kma_switch_arm7_bulk.h"\n')]
        for pc in sites:
            # Run after the scheduler publishes a deadline on slice entry.
            anchor = f"    g_cpu.R[15] = 0x{pc}u;\n    if (runtime_should_yield()) return;\n"
            additions.append((anchor, HOOKS[pc]))
        for anchor, call in additions:
            if text.count(anchor) != 1:
                raise ValueError(f"Unexpected ARM7 service site {anchor!r} in {path}")
            # Later stages can insert other headers after runtime_arm.h.
            if call.startswith("#include") and call in text:
                continue
            if anchor + call not in text:
                text = text.replace(anchor, anchor + call)
        if text != original:
            path.write_text(text, encoding="utf-8")
