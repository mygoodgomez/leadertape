// The take being recorded, live from the server: its status, the meters and its last six minutes.

import { useEffect, useRef, useState } from "react";
import { takeTold } from "./activity";
import {
  setOnline, type RecordMessages, type RecordMeter, type RecordSnapshot, type RecordStatus, type RecordWave,
} from "./api";

export const FLOOR_DB = -60;                 // the meters' and waveform's lowest level
export const TARGET: [number, number] = [-16, -6];   // where the loudest parts should peak (levels.TARGET)
const HOLD_MS = 2000;                        // how long a meter holds its peak
export const FRAME_S = 0.05;                 // a meter frame
export const BYTES_PER_SAMPLE = 3;           // 24-bit
export const WINDOW_S = 6 * 60;              // how much of the take the waveform shows: the last six minutes
export const WINDOW_FRAMES = WINDOW_S / FRAME_S;

/** How far up the meters' scale a level is, 0–1: `FLOOR_DB` at the bottom, full scale at the top. */
export function pos(db: number) {
  return Math.min(1, Math.max(0, (db - FLOOR_DB) / -FLOOR_DB));
}

/** The last six minutes of the take at the meters' rate, each frame's peak (dBFS, the louder channel), from the
 * frames the server sends: frame f is at `peaks[f % WINDOW_FRAMES]`, for the last WINDOW_FRAMES of `frames`. */
export interface Recent { peaks: Float32Array; frames: number }

/** The last six minutes, from the whole take's waveform the server keeps (recorder.Wave, each point `per` frames):
 * as fine as it is, until the frames that follow come one by one. */
function recentOf(w: RecordWave): Recent {
  const r: Recent = { peaks: new Float32Array(WINDOW_FRAMES).fill(-Infinity), frames: w.frames };
  for (let f = Math.max(0, w.frames - WINDOW_FRAMES); f < w.frames; f++) {
    r.peaks[f % WINDOW_FRAMES] = w.points[Math.floor(f / w.per)] ?? -Infinity;
  }
  return r;
}

export interface Channel { level: number; hold: number; holdAt: number; clip: boolean }

function nextMeters(prev: Channel[], m: RecordMeter): Channel[] {
  const now = Date.now();
  return m.clip.map((clipped, ch) => {
    const level = Math.max(...m.peaks.map((p) => p[ch] ?? -Infinity));
    const p = prev[ch] ?? { level: -Infinity, hold: -Infinity, holdAt: 0, clip: false };
    const hold = level >= p.hold || now - p.holdAt > HOLD_MS;
    return { level, hold: hold ? level : p.hold, holdAt: hold ? now : p.holdAt, clip: p.clip || clipped };
  });
}

/** The take: its status, its last six minutes and the meters, live from /api/record/events. The recording's time
 * goes to the activity too (`takeTold`), so every clock on the page counts from the same moment. */
export function useTake() {
  const [status, setStatus] = useState<RecordStatus | null>(null);
  const [meters, setMeters] = useState<Channel[]>([]);
  const recent = useRef<Recent>(recentOf({ points: [], per: 1, frames: 0 }));

  useEffect(() => {
    const es = new EventSource("/api/record/events");
    es.onopen = () => setOnline(true);
    es.addEventListener("snapshot", (e) => {
      const { wave, seq: _seq, ...rest } = JSON.parse((e as MessageEvent).data) as RecordSnapshot;
      recent.current = recentOf(wave);
      takeTold(rest);
      setStatus(rest);
    });
    es.addEventListener("status", (e) => {
      const s = JSON.parse((e as MessageEvent).data) as RecordStatus;
      if (s.phase === "starting") {                     // a new take: a new waveform and meters
        recent.current = recentOf({ points: [], per: 1, frames: 0 });
        setMeters([]);
      }
      takeTold(s);
      setStatus(s);
    });
    es.addEventListener("messages", (e) => {
      const m = JSON.parse((e as MessageEvent).data) as RecordMessages;
      setStatus((s) => s && { ...s, ...m });
    });
    es.addEventListener("meter", (e) => {
      const m = JSON.parse((e as MessageEvent).data) as RecordMeter;
      const r = recent.current;
      for (const p of m.peaks) r.peaks[r.frames++ % WINDOW_FRAMES] = Math.max(...p);
      setMeters((prev) => nextMeters(prev, m));
    });
    es.onerror = () => {
      if (es.readyState === EventSource.CONNECTING) setOnline(false);
    };
    return () => es.close();
  }, []);

  return { status, meters, recent, setStatus, resetClips: () => setMeters((ms) => ms.map((c) => ({ ...c, clip: false }))) };
}
