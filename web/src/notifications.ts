// The notifications macOS shows for Leadertape: which there are, what each says (in the server's own words: notices.py), and
// what the switch for all of them does.

import type { NotifySettings } from "./api";

export type NoticeKind = Exclude<keyof NotifySettings, "on">;

/** `says`: one as it'd be shown, about a made-up record. `when`: what it's sent for. */
export const NOTICES: { kind: NoticeKind; label: string; when: string; says: string }[] = [
  { kind: "review", label: "Ready to review", when: "When “ID tracks” finishes.", says: "Ready to review: Halden Ross – Night Shift EP" },
  { kind: "made", label: "Files made", when: "When making the files finishes.", says: "Files made: Halden Ross – Night Shift EP" },
  { kind: "failed", label: "Something failed", when: "When “ID tracks” or making the files stops with an error.",
    says: "Making the files failed: Pale Circuit – Chalk Lines" },
  { kind: "take_stopped", label: "A recording stopped by itself",
    when: "When the interface goes away or another app changes its sample rate, the disk is almost full, or the recorder stops while the record plays.",
    says: "Recording stopped at 14:02: the interface went away. Halden Ross – Night Shift EP" },
  { kind: "take_end", label: "A recording reached the end of the record", when: "With “Auto-stop recording when the record ends”.",
    says: "Needle's up: Halden Ross – Night Shift EP, 25:46 recorded" },
];

const settingsOf = (each: (kind: NoticeKind) => boolean): NotifySettings => {
  const now = Object.fromEntries(NOTICES.map(({ kind }) => [kind, each(kind)])) as Omit<NotifySettings, "on">;
  return { on: Object.values(now).some(Boolean), ...now };
};

/** Whether one is shown: not while they're all off, whatever was chosen before. */
export function isOn(now: NotifySettings, kind: NoticeKind): boolean {
  return now.on && now[kind];
}

/** The switch for all of them: on, off, or some of them. */
export function allOn(now: NotifySettings): boolean | "some" {
  const on = NOTICES.filter(({ kind }) => isOn(now, kind)).length;
  return on === NOTICES.length ? true : on ? "some" : false;
}

/** All five on, or none. (Pressed halfway, it's on.) */
export function switchAll(on: boolean): NotifySettings {
  return settingsOf(() => on);
}

/** One of them switched, the others as they're shown now. */
export function switchOne(now: NotifySettings, kind: NoticeKind, on: boolean): NotifySettings {
  return settingsOf((k) => (k === kind ? on : isOn(now, k)));
}
