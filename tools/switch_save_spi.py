"""Batch the USA ARM7 SPI busy loop and resume the SDK copy loop in-slice."""

from pathlib import Path


SPI_CALL = "    kma_arm7_batch_spi_wait();\n"
COPY_CALL = "    kma_arm7_copy_words();\n"
POLL = "    if (runtime_should_yield()) return;\n"
YIELD = "if (runtime_slice_yield()) { g_cpu.R[15] = 0x037FE820u; return; }"
FAST_YIELD = YIELD.replace("if (", "if (g_runtime_cycles >= g_nds_fast_limit && ")

# Keep both profiling gates and the bus-event ring in guest read order.
# A watch on SPICNT needs per-instruction clock values, so decline there.
BUS_HELPER = """extern "C" bool kma_arm7_record_spi_reads(uint64_t count, uint32_t value) {
    constexpr uint32_t addr = 0x040001C0u;
    if (watch_addr(addr, 2u)) return false;
    for (uint64_t i = 0; i < count; ++i) {
        NdsEmuBusRegion emu_bus(addr);
        nds_pc_profile_note_mmio(g_nds_active, addr, false);
        ring_push(0, 2, addr, value);
    }
    return true;
}

"""


def _insert(path: Path, additions: tuple[tuple[str, str], ...]) -> None:
    original = text = path.read_text(encoding="utf-8")
    for anchor, addition in additions:
        if text.count(anchor) != 1:
            raise ValueError(f"Unexpected SPI site {anchor!r} in {path}")
        if addition.startswith("#include") and addition in text:
            continue
        if anchor + addition not in text:
            text = text.replace(anchor, anchor + addition)
    if text != original:
        path.write_text(text, encoding="utf-8")


def _copy_resume(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    start = text.index("L_037FE820:\n")
    stop = text.index("L_037FE830:\n", start)
    old = text[start:stop]
    if COPY_CALL not in old or "A blt 0x037fe820" not in old or POLL not in old:
        raise ValueError(f"Expected staged ARM7 copy loop in {path}")
    # A resumed slice may publish its first fast limit in this poll.
    # Run the existing bulk copy immediately afterwards. The limit never
    # exceeds the current slice cap, so no yield is possible below it.
    body = old.replace(COPY_CALL, "").replace(POLL, POLL + COPY_CALL, 1)
    body = body.replace(YIELD, FAST_YIELD)
    if body.count(FAST_YIELD) != 1:
        raise ValueError(f"Unexpected copy loop branch in {path}")
    if body != old:
        path.write_text(text[:start] + body + text[stop:], encoding="utf-8")


def stage_save_spi(banks: Path, runner: Path) -> None:
    for name in ("main_03", "runtime_037f7d1c_01"):
        _copy_resume(banks / f"kma_arm7_{name}.c")
    src = Path(__file__).resolve().parents[1] / "runtime/switch/save_spi.h"
    dest = banks / "kma_switch_save_spi.h"
    if not dest.exists() or dest.read_bytes() != src.read_bytes():
        dest.write_bytes(src.read_bytes())
    _insert(banks / "kma_arm7_runtime_037f7d1c_02.c", (
        ('#include "runtime_arm.h"\n', '#include "kma_switch_save_spi.h"\n'),
        ("    g_cpu.R[1] = _v_03803002;\n", SPI_CALL),
    ))
    _insert(runner / "src/bus.cpp", (("    ring_push(0, 2, addr, v);\n    return v;\n}\n\n",
                                      BUS_HELPER),))
