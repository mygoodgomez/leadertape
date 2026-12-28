// Does the release picked fit the recording? The one plain answer, as Release info gives it: a sign, a title, why in a
// line, and what can be done about it.

import type { FitCheck } from "./api";

export interface FitSaid {
  sign: "right" | "look" | "unknown" | null;      // null: nothing to look at (it was kept)
  title: string;
  why: string;
  keep: string | null;                            // what the button that keeps it says, when it doesn't fit
  use: string | null;                             // what the button that picks the one that fits says, when there's one
}

/** What the page says of a check, but one still being made. */
export function fitSaid(fit: FitCheck): FitSaid {
  const none = { keep: null, use: null };
  switch (fit.state) {
    case "fits":
      return { sign: "right", title: "This fits your recording", why: fit.says, ...none };
    case "misfit":
      return {
        sign: "look", title: fit.speed ? "Part of the recording may be at the wrong speed" : "This doesn't fit your recording",
        why: fit.says, keep: fit.name ? `Keep ${fit.name}` : "Keep this one",
        use: fit.other ? `Use ${fit.other_name || "another pressing"} instead` : null,
      };
    case "kept":
      return { sign: null, title: "", why: `You kept ${fit.name || "this one"}.` + (fit.tracks ? ` It lists ${fit.tracks} track${fit.tracks === 1 ? "" : "s"}.` : ""), ...none };
    default:
      return { sign: "unknown", title: "This can't be checked", why: fit.says, ...none };
  }
}

/** What to do about one that doesn't fit, beside the button it holds back. */
export function misfitHint(fit: Pick<FitCheck, "speed">): string {
  return fit.speed ? "Record it again at the right speed, or keep this one." : "Pick one that fits, or keep this one.";
}

/** What the buttons can't say in as many words. */
export const MISFIT_TIP = "ID tracks puts each start and end where the release says the tracks are, so with one that doesn't fit "
  + "they could be in the wrong places. You can move them in Review.";
