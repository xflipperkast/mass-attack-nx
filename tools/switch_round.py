"""Specialize the common scheduler round and reuse periodic deadlines."""

from pathlib import Path


def _edit(path: Path, changes: list[tuple[str, str]]) -> None:
    original = text = path.read_text(encoding="utf-8")
    # stage_deadlines rewrites both the periodic minimum and the catch-up
    # calls. It only installs this include after matching the round code.
    if '#include "kma_deadlines.h"' in text and '#include "kma_round.h"' in text:
        return
    for old, new in changes:
        if text.count(new) == 1:
            continue
        if text.count(old) != 1:
            raise ValueError(f"Unexpected {path.name} near {old[:80]!r}")
        text = text.replace(old, new)
    if original != text:
        path.write_text(text, encoding="utf-8")


def stage_round(runner: Path) -> None:
    src = runner / "src"
    header = src / "kma_round.h"
    data = (Path(__file__).resolve().parents[1] / "runtime/switch/round.h").read_bytes()
    if not header.exists() or header.read_bytes() != data:
        header.write_bytes(data)
    include = ('#include "kma_device_span.h"', '#include "kma_device_span.h"\n#include "kma_round.h"')
    _edit(src / "scheduler.cpp", [
        include,
        ("uint64_t g_profile_rounds = 0;", """uint64_t g_profile_rounds = 0;
uint64_t kma_next_sample = 0;
KmaRoundEvents kma_events;"""),
        ("    g_profile_rounds = 0;", "    g_profile_rounds = 0;\n    kma_next_sample = 0;"),
        ("""    constexpr uint64_t kLine = 2130;
    constexpr uint64_t kHblankStart = 1584;
    const uint64_t line_base = (g_sys_timestamp / kLine) * kLine;
    const uint64_t pos = g_sys_timestamp - line_base;
    const uint64_t lcd = (pos < kHblankStart) ? (line_base + kHblankStart)
                                               : (line_base + kLine);

    const uint64_t spu = (g_sys_timestamp / 1024u + 1u) * 1024u;

    // RTC ScheduleTimer carries the 33,513,982/32,768 fractional remainder,
    // so deadline N is floor(N*33513982/32768), starting at N=1 (1022).
    constexpr uint64_t kRtcNumerator = 33513982u;
    constexpr uint64_t kRtcDenominator = 32768u;
    const uint64_t rtc_n =
        ((g_sys_timestamp + 1u) * kRtcDenominator - 1u) / kRtcNumerator + 1u;
    const uint64_t rtc = (rtc_n * kRtcNumerator) / kRtcDenominator;""",
         "    const uint64_t periodic = kma_events.next(g_sys_timestamp);"),
        ("""                             std::min(synth,
                                      std::min(rtc, std::min(spu, lcd)))));""",
         "                             std::min(synth, periodic)));"),
        ("void scheduler_run_round() {\n    RoundActivityGuard round_activity;",
         """template<bool sample>
static void kma_run_round() {
    RoundActivityGuard round_activity;"""),
        ("""    const uint64_t modulus = profile_modulus();
    const bool sample = modulus && ((g_profile_rounds++ % modulus) == 0u);
    g_sample_active = sample;""",
         """    // The sample decision is fixed throughout a round.
    g_sample_active = sample;"""),
        ("""    } else {
        nds_tick_display(rendezvous);
        nds_tick_spu(rendezvous);
        nds_wifi_run_events(rendezvous);
        nds_tick_rtc(rendezvous);
        nds_run_system_events(rendezvous);
    }""", """    } else {
        kma_events.run(rendezvous);
    }"""),
        ("void scheduler_performance_io_fence() {", """void scheduler_run_round() {
    // profile_modulus is process-fixed. Sample the same rounds as
    // (rounds++ % modulus) == 0, avoiding division on every iteration.
    const uint64_t modulus = profile_modulus();
    if (modulus && g_profile_rounds++ == kma_next_sample) {
        kma_next_sample += modulus;
        kma_run_round<true>();
    } else {
        kma_run_round<false>();
    }
}

void scheduler_performance_io_fence() {"""),
    ])
    _edit(src / "io.cpp", [
        include,
        ("void nds_tick_display(unsigned long long cyc) {",
         """void KmaRoundEvents::run(uint64_t now) const {
    // An instruction may overshoot the chosen boundary. Use the actual
    // rendezvous and fall back to full catch-up on discontinuities.
    if (g_display_last == start && now >= start && now < lcd)
        g_display_last = now;
    else
        nds_tick_display(now);
    nds_tick_spu(now);
    nds_wifi_run_events(now);
    if (now >= rtc || now < start || g_rtc_processed_ticks < rtc_ticks)
        nds_tick_rtc(now);
    // CPU, DMA and device activity may install new deadlines mid-round.
    if (nds_next_system_event_time() <= now)
        nds_run_system_events(now);
}

void nds_tick_display(unsigned long long cyc) {"""),
    ])
