"""Use the Switch scheduler's existing Run decision at instruction boundaries."""

from pathlib import Path


def stage_cpu_slice(runner: Path) -> None:
    src = runner / "src"
    runtime = src / "runtime_arm.cpp"
    scheduler = src / "scheduler.cpp"
    old_cpu = cpu = runtime.read_text(encoding="utf-8")
    old_sched = sched = scheduler.read_text(encoding="utf-8")
    include = '#include "kma_cpu_slice.h"\n'
    call = "    kma_begin_cpu_slice(cap, entry == KmaSliceState::Run);"
    if include not in cpu:
        publish = 'extern "C" void runtime_publish_fast_limit(void) { publish_fast_limit(); }\n'
        full = """    g_yield_poll_hint = 0u;
    // The second "all clear" exit: the full faithful scan found nothing to
    // service, so it is safe to publish a fresh deadline.
    publish_fast_limit();"""
        cap = """        const bool cycle_cap_hit =
            g_cycle_cap != 0 && g_runtime_cycles >= g_cycle_cap;"""
        if any(cpu.count(token) != 1 for token in (publish, full, cap)):
            raise ValueError("Unexpected instruction poll in runtime_arm.cpp")
        # All full-scan exits on an expired cap unwind. A breakpoint still
        # needs the original ordering because it can issue a terminal halt.
        cpu = cpu.replace(publish, publish + include)
        cpu = cpu.replace(full, "    g_yield_poll_hint = 0u;\n    kma_publish_checked_slice();")
        cpu = cpu.replace(cap, cap + """
        if (cycle_cap_hit && !break_pc_hit) {
            g_nds_unwinding = 1u;
            return true;
        }""")

    if call not in sched:
        anchor = '#include "kma_round.h"\n'
        begin = "    nds_slice_begin(cap);"
        if (sched.count(anchor) != 1 or sched.count(begin) != 1 or
                "if (entry == KmaSliceState::Wake)" not in sched):
            raise ValueError("stage_cpu_slice must run after device span and round staging")
        sched = sched.replace(anchor, anchor +
                              'extern "C" void kma_begin_cpu_slice(unsigned long long, bool);\n')
        sched = sched.replace(begin, call)

    helper = (Path(__file__).resolve().parents[1] / "runtime/switch/cpu_slice.h").read_bytes()
    dest = src / "kma_cpu_slice.h"
    if not dest.exists() or dest.read_bytes() != helper:
        dest.write_bytes(helper)
    if old_cpu != cpu:
        runtime.write_text(cpu, encoding="utf-8")
    if old_sched != sched:
        scheduler.write_text(sched, encoding="utf-8")
