"""Batch empty items in the ARM9 save screen's 46-entry list scan."""

from pathlib import Path


def stage_arm9_scan(banks: Path, runner: Path) -> None:
    shard = banks / "kma_arm9_boot_03.c"
    runtime = runner / "src/runtime_arm.cpp"
    bank = shard.read_text(encoding="utf-8")
    text = runtime.read_text(encoding="utf-8")
    declaration = 'extern bool kma_arm9_empty_scan(void (*)(void), void (*)(void));\n'
    anchor = '#include "runtime_arm.h"\n'
    entry = "L_0202747E:\n"
    call = ("    if (kma_arm9_empty_scan(kma_arm9_boot_tfunc_02027478, "
            "kma_arm9_boot_tfunc_020273D4)) goto L_02027492;\n")
    depth = 'extern "C" uint32_t runtime_call_stack_depth(void) { return g_crs_depth; }\n'
    include = '#include "kma_arm9_scan.h"\n'
    for token in (anchor, entry, "L_02027492:\n", "g_cpu.R[14] = 0x02026486u;",
                  "g_cpu.R[14] = 0x0202648Cu;", "_blt_02027484 = (g_cpu.R[14] + 0x00000F6Au",
                  "_blt_0202748A = (g_cpu.R[14] + 0x00000F80u",
                  "/* 0202748E  0202748e T cmps r4,#0x2e */"):
        if bank.count(token) != 1:
            raise ValueError(f"Unexpected ARM9 list scan near {token}")
    if text.count(depth) != 1:
        raise ValueError("Unexpected call-return stack implementation")
    if declaration not in bank:
        bank = bank.replace(anchor, anchor + declaration)
    if entry + call not in bank:
        bank = bank.replace(entry, entry + call)
        shard.write_text(bank, encoding="utf-8")
    if include not in text:
        runtime.write_text(text.replace(depth, depth + include), encoding="utf-8")
    helper = (Path(__file__).resolve().parents[1] / "runtime/switch/arm9_scan.h").read_bytes()
    dest = runtime.with_name("kma_arm9_scan.h")
    if not dest.exists() or dest.read_bytes() != helper:
        dest.write_bytes(helper)
