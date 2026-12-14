"""Adapt host PCM playback to short periods of slower Switch rendering."""
from pathlib import Path

INCLUDE = '#include "kma_switch_audio_output.h"\n'


def _edit(text: str, anchor: str, replacement: str) -> str:
    if text.count(anchor) != 1:
        raise ValueError(f"Unexpected Switch audio source near {anchor!r}")
    return text.replace(anchor, replacement)


def _cold_start(text: str) -> str:
    if "queue.output.pace(" not in text:
        finish = "    queue.output.finish(SDL_GetPerformanceCounter(), queued,"
        cap = "    while (throttle && queued > pace_floor) {"
        text = _edit(text, cap, "    const bool full = throttle && queued > pace_floor;\n" + cap)
        text = _edit(text, finish, """    const auto deadline = queue.output.pace(
        SDL_GetPerformanceCounter(), SDL_GetPerformanceFrequency(), kAudioFrequency, queued, throttle && !full);
    if (deadline && SDL_GetPerformanceCounter() < deadline) {
        do {
            if (!nds_arm9_native_prepare_idle(1000)) SDL_Delay(1);
        } while (SDL_GetPerformanceCounter() < deadline);
        queued = audio_queue_count(device, queue);
    }
""" + finish)
    if "queue.output.startup_silence(" in text:
        return text
    process = "        frames = queue.output.process("
    return _edit(text, process, """        if (!throttle) {
            const auto deadline = queue.output.startup_silence(
                samples.data(), frames, SDL_GetPerformanceCounter(),
                SDL_GetPerformanceFrequency(), kAudioFrequency, throttle);
            if (deadline) {
                while (SDL_GetPerformanceCounter() < deadline) SDL_Delay(1);
                continue;
            }
        }
""" + process)


def stage_audio_output(runner: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "runtime/switch/audio_output.h"
    target = runner / "src/kma_switch_audio_output.h"
    if not target.exists() or target.read_bytes() != source.read_bytes():
        target.write_bytes(source.read_bytes())
    path = runner / "src/frontend.cpp"
    text = path.read_text(encoding="utf-8")
    # Keep one extra callback in reserve for alternating 10/30 ms frames.
    # Also update an already staged frontend in incremental builds.
    old_queue = "constexpr uint32_t kAudioQueueFrames = 2048;"
    new_queue = "constexpr uint32_t kAudioQueueFrames = 3072;"
    if new_queue not in text:
        text = _edit(text, old_queue, new_queue)
    text = text.replace("63 ms target, shedding", "94 ms target, shedding")
    if INCLUDE in text:
        text = _cold_start(text.replace("then pace at two.", "then pace at three."))
        if text != path.read_text(encoding="utf-8"):
            path.write_text(text, encoding="utf-8")
        return
    text = _edit(text, '#include "frontend.h"\n', '#include "frontend.h"\n' + INCLUDE)
    start = text.index("// Playback starts only once kAudioStartFrames")
    end = text.index("constexpr uint32_t kAudioFrameBytes", start)
    text = text[:start] + """// Start after three SDL callbacks (~94 ms), then pace at three.
constexpr uint32_t kAudioStartFrames = 3072;
""" + text[end:]
    text = _edit(text, "struct AudioQueue {\n", "struct AudioQueue {\n    KmaAudioOutput output;\n")
    start = text.index("uint32_t drain_audio(")
    end = text.index("void clear_audio_queue(", start)
    drain = text[start:end]
    drain = _edit(drain, "std::array<int16_t, 2048> samples{};",
                  "std::array<int16_t, KmaAudioOutput::capacity * 2u> samples;")
    drain = _edit(drain, "const uint32_t frames = owned_pcm", "uint32_t frames = owned_pcm")
    drain = _edit(drain, "        bool pushed = false;", """        frames = queue.output.process(
            samples.data(), frames, audio_queue_count(device, queue), kAudioQueueFrames,
            SDL_GetPerformanceCounter(), SDL_GetPerformanceFrequency(), kAudioFrequency, throttle);
        bool pushed = false;""")
    drain = _edit(drain, "    return queued;\n}", """    queue.output.finish(SDL_GetPerformanceCounter(), queued,
                        queue.underruns.load(std::memory_order_relaxed), throttle);
    return queued;
}""")
    text = text[:start] + drain + text[end:]
    clear = "void clear_audio_queue(const NdsAudioDevice& device, AudioQueue& queue) {\n"
    text = _edit(text, clear, clear + "    queue.output.reset();\n")
    path.write_text(_cold_start(text), encoding="utf-8")
