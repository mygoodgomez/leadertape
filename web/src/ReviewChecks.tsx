// The things to check about the whole recording, above it: one row each. (One about a track is on its row, and one
// about a release on its heading: ReviewTracks.tsx. Which goes where: checks.ts.)

import type { CheckKind, Fix, Plan, PlanCheck } from "./api";
import { dismissWord, said } from "./checks";
import { FIX_TIPS } from "./Cleanup";
import { BRACKETED, Brackets, cx, help, Icon, Tip } from "./ui";

/** Each kind's name (short: the tip says what it means), and what it means. */
export const KINDS: Record<CheckKind, [string, string?]> = {
  speed: ["Speed", "The turntable's speed. A record played at the wrong speed (a 45 at 33⅓) gets its track changes wrong too: record it again at the right speed. A turntable a little fast or slow, measured from the locked groove, makes every file a little sharp or flat: set its pitch control right, or turn on Turntable speed in Cleanup."],
  split: ["Track change", "Leadertape isn't sure where one track ends and the next starts. Listen across it and move the end or start if it's wrong."],
  cut_off: ["Cut off?", "The track's length is far off the release's, or it stops without fading out: it may be cut off or run into the next. Listen to its ending and move its start or end if needed."],
  overlap: ["Shared music", "There's no gap between the two, so both files have the moment where one goes into the next: the first fades out over it, and the second fades in. To have them play on without a break, turn on “Runs straight into”; or move the start or the end."],
  not_found: ["No match", "The track's preview wasn't found where it was placed: it may be the wrong track, or elsewhere in the recording. Listen, and move its start or end if needed."],
  clipping: ["Clipping", "The recording level was too high here: the waveform is cut flat where it hit the top of the recording's range. Listen to the recording, and if it crackles or distorts, record the side again aiming between −16 and −6 dBFS."],
  dropout: ["Dropout", "The music cuts to digital silence for a moment, which a record can't do. The computer or audio interface missed some audio while recording. Record it again with a larger buffer size."],
  quiet: ["Too quiet", "The recording level was too low. If this app turns up the volume, the noise of what was recorded will come up too. Record the side again aiming between −16 and −6 dBFS."],
  hum: ["Hum", "A mains hum (50 or 60 Hz and its harmonics) between the tracks, most often from the turntable's ground wire. Connect it and record again."],
  wow: ["Off-centre", "The record's hole isn't at the centre of its grooves, so held notes rise and fall in pitch once a turn, more towards the label. Re-centre the record and record the side again, or turn on Wow in Cleanup."],
  channels: ["Channels", "Something's wrong with the left and right channels: one silent, one quieter on every track, or one wired the wrong way round. Put it right and record again."],
  preview: ["No preview", "Other tracks on the release had preview audio to find in the recording, but this one didn't, so it was placed by its length and the gaps around it. Listen to check it's the right track."],
  tracklist: ["Tracklist", "A track that may or may not be on the recording, or isn't on the release found (so it gets no track number)."],
  screenshot: ["Screenshot", "The screenshot cut off some text, so a title or album may be incomplete. Check the tags."],
  limit_cap: ["Limit cap", "Reaching the target loudness needed more limiting than the cap allows, so these are a little quieter than the target. Fine to leave, or raise the cap under Loudness to make them louder."],
  loudness: ["Volume", "The MP3 still peaks higher than it should after limiting, or a track was turned down as the EQ or cleanup took it over 0 dB."],
  cleanup: ["Cleanup", "The cleanup did something unusual here: listen to it."],
  release: ["Release"],
  art: ["Cover art"],
  other: ["Other"],
};

/** Where a thing to check takes you, to look at it or put it right. */
export interface Destination {
  label: string;
  go: () => void;
}

/** Where a check takes you: a moment on the waveform, or the cleanup, which can put it right. */
export function destination(c: PlanCheck, plan: Plan, onShowAt: (t: number) => void, onCleanup: () => void): Destination | null {
  if (c.at !== null) return { label: "Show", go: () => onShowAt(c.at!) };
  if (c.kind === "loudness" || c.kind === "limit_cap") return { label: "Volume", go: onCleanup };
  if (c.kind === "cleanup" || c.kind === "wow" || (c.kind === "speed" && plan.settings.speed.by)) return { label: "Cleanup", go: onCleanup };
  return null;
}

/** What a check's kind means, and that it can be fixed here too, when it can. */
function meaning(c: PlanCheck): string | undefined {
  return c.fix ? `${KINDS[c.kind][1]} When you can't, Fix puts it right in the files.` : KINDS[c.kind][1];
}

/** What can be done about a check, in brackets: go to it, fix it in the files, and take it off the list. */
export function CheckActions({ check, to, onFix, onDismiss, className }: {
  check: PlanCheck; to: Destination | null; onFix?: (fix: Fix) => void; onDismiss: () => void; className?: string;
}) {
  const { fix } = check;
  return (
    <span className={cx("flex shrink-0 gap-3", className)}>
      {to && <button type="button" className={cx(BRACKETED, "leading-5")} onClick={to.go}><Brackets>{to.label}</Brackets></button>}
      {fix && onFix && (
        <button type="button" className={cx(BRACKETED, "leading-5")} onClick={() => onFix(fix)} {...help(FIX_TIPS[fix])}>
          <Brackets>Fix</Brackets>
        </button>
      )}
      <button type="button" className={cx(BRACKETED, "leading-5")} onClick={onDismiss} {...help("Take this off the list")}>
        <Brackets>{dismissWord(check.kind)}</Brackets>
      </button>
    </span>
  );
}

export function RecordingChecks({ checks, plan, onShowAt, onCleanup, onFix, onDismiss }: {
  checks: PlanCheck[]; plan: Plan; onShowAt: (t: number) => void; onCleanup: () => void; onFix: (fix: Fix) => void;
  onDismiss: (id: string) => void;
}) {
  if (!checks.length) return null;
  return (
    <ul aria-label="To check about the recording" className="mb-4 border border-ink bg-panel text-sm">
      {checks.map((c) => (
        <li key={c.id} className="flex flex-wrap items-start gap-x-4 gap-y-1 border-b border-line px-4 py-3 last:border-b-0">
          <span className="flex w-32 shrink-0 items-start gap-2 font-medium">
            <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-accent-ink" />
            <Tip tip={meaning(c)}>{KINDS[c.kind][0]}</Tip>
          </span>
          <p className="min-w-0 flex-[1_1_18rem]">{said(c, plan.tracks)}</p>
          <CheckActions check={c} to={destination(c, plan, onShowAt, onCleanup)} onFix={onFix} onDismiss={() => onDismiss(c.id)} className="ml-auto" />
        </li>
      ))}
    </ul>
  );
}
