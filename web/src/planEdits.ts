// Changing a rip's plan: every change saved straight away, and undone with ⌘Z.

import { useCallback, useRef, useState } from "react";
import { api, type Plan, type PlanEdit } from "./api";

const SAVING_AFTER_MS = 400;   // a save quicker than this isn't announced, so the title bar doesn't blink

/** Saving edits to the plan, with ⌘Z to undo them. The rip page holds it, so the header's release fields
 * share the undo history with the rest. */
export function usePlanEdits(jobId: string, onPlan: (p: Plan) => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const history = useRef<PlanEdit[]>([]);

  // The saves and undos still on their way. ⌘Z waits for them: an edit can be undone only once its save
  // has answered, so pressed any sooner it would do nothing, or undo the edit before.
  const busy = useRef<Promise<unknown>>(Promise.resolve());

  const send = useCallback(async (body: PlanEdit, undo?: PlanEdit) => {
    const slow = setTimeout(() => setSaving(true), SAVING_AFTER_MS);
    setError(null);
    try {
      onPlan(await api.edit(jobId, body));
      if (undo) history.current.push(undo);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      clearTimeout(slow);
      setSaving(false);
    }
  }, [jobId, onPlan]);

  const edit = useCallback((body: PlanEdit, undo?: PlanEdit) => {
    const sent = send(body, undo);
    busy.current = Promise.all([busy.current, sent]);
    return sent;
  }, [send]);

  /** Undo the last edit, once everything before this has been saved (so two ⌘Zs undo two edits, in order). */
  const undo = useCallback(() => {
    const done = busy.current.then(async () => {
      const last = history.current.pop();
      if (last) await send(last);   // with no inverse, so undoing doesn't add to the history
    });
    busy.current = done;
    return done;
  }, [send]);

  /** Change a release's tags, through its first track. */
  const saveTags = useCallback((i: number, tags: Record<string, string>, before: Record<string, string>) =>
    edit({ tags: { [i]: tags } }, { tags: { [i]: before } }), [edit]);

  /** Choose a release's cover: one kept with `api.keepCover` (its name), or null for the release's own. */
  const saveCover = useCallback((release: string, cover: string | null, before: string | null) =>
    edit({ covers: { [release]: cover } }, { covers: { [release]: before } }), [edit]);

  /** Forget what could be undone: the plan is another now (its tracks were ID'd again, or that was reverted). */
  const forget = useCallback(() => { history.current = []; }, []);

  return { edit, undo, forget, saveTags, saveCover, saving, error, setError, canUndo: history.current.length > 0 };
}
export type PlanEditor = ReturnType<typeof usePlanEdits>;
