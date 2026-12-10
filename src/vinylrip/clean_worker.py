"""Run audio through plugins in a child process: `python -m vinylrip.clean_worker job.json`.

Plugins (a decrackle plugin, or pedalboard's own effects) run here, not in the main process, so a plugin that
crashes can't take the whole run down with it. The job file says what to read, what to write and
which plugins to run:

    {"input": "...", "output": "...", "start": 0.0 | null, "end": 123.4 | null, "chunk_seconds": 10,
     "gain_db": 0.0,
     "plugins": [{"vst3": "/Library/.../Decrackle.vst3", "params": {"strength": 2.0}},
                 {"builtin": "BrickwallLimiter", "params": {"ceiling_db": -1.0, "true_peak": true}}]}

Output is a 32-bit float WAV at the input's sample rate, exactly as long as the input (or the
start..end slice of it) and time-aligned with it: each plugin's reported latency is flushed out at the
end, and pedalboard removes it at the start.
"""

import json
import sys

import numpy as np


def build_board(specs: list[dict]):
    import pedalboard

    plugins = []
    for spec in specs:
        if "vst3" in spec:
            plugin = pedalboard.load_plugin(spec["vst3"])
        else:
            plugin = getattr(pedalboard, spec["builtin"])()
        for key, value in spec.get("params", {}).items():
            setattr(plugin, key, value)
        plugins.append(plugin)
    return pedalboard.Pedalboard(plugins)


def latency_samples(board) -> int:
    total = 0
    for plugin in board:
        total += int(getattr(plugin, "reported_latency_samples", 0) or 0)
    return total


def run(job: dict) -> dict:
    import pedalboard
    from pedalboard.io import AudioFile

    board = build_board(job["plugins"])
    gain = 10 ** (job.get("gain_db", 0.0) / 20)
    with AudioFile(job["input"]) as src:
        sr = src.samplerate
        channels = src.num_channels
        first = int(round((job.get("start") or 0.0) * sr))
        last = src.frames if job.get("end") is None else min(src.frames, int(round(job["end"] * sr)))
        total = max(0, last - first)
        src.seek(first)
        chunk = int(job.get("chunk_seconds", 10) * sr)
        flush = latency_samples(board) + chunk
        written = 0
        peak = 0.0
        with AudioFile(job["output"], "w", samplerate=sr, num_channels=channels, bit_depth=32) as dst:
            read = 0
            board.reset()
            while written < total:
                if read < total:
                    block = src.read(min(chunk, total - read))
                    read += block.shape[1]
                    if gain != 1.0:
                        block = block * gain
                else:
                    block = np.zeros((channels, min(chunk, flush)), dtype=np.float32)
                    flush -= block.shape[1]
                    if flush < 0:
                        raise RuntimeError("the plugins never returned the end of the audio")
                out = board.process(block.astype(np.float32), sr, reset=False)
                out = out[:, : total - written]
                if out.shape[1]:
                    peak = max(peak, float(np.abs(out).max()))
                    dst.write(out)
                    written += out.shape[1]
    return {"frames": written, "sample_rate": sr, "channels": channels, "peak": peak,
            "pedalboard": pedalboard.__version__}


def main() -> int:
    job = json.load(open(sys.argv[1]))
    result = run(job)
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
