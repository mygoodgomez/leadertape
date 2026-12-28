// A rip as its page follows it: the rip, what it says as it runs, and its plan.

import { useCallback, useEffect, useState } from "react";
import { ACTIVE, api, ApiError, problem, setOnline, STOPPED, type Job, type Plan, type ProgressEvent } from "./api";

/** The job, its progress events (replayed, then live) and, once there is one, its plan. */
export function useJob(id: string) {
  const [job, setJob] = useState<Job | null>(null);
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  // Its plan, once the tracks are ID'd (none yet: a 404). One this Leadertape can't read (a newer one saved it) is
  // said instead of the rip, as a rip it can't read is.
  const loadPlan = useCallback(() => api.plan(id).then(setPlan).catch((e) => {
    if (e instanceof ApiError && e.status === 400) setError(problem(e));
    else setPlan(null);
  }), [id]);

  useEffect(() => {
    let closed = false;
    setEvents([]);
    const es = new EventSource(`/api/jobs/${id}/events`);
    // Each connection replays the job's events from the start, so a reconnect starts the list again. The replay
    // is shown all at once, with the job that follows it: a part of it on its own could be the last run's (its
    // tracks made) without the marker that starts this one.
    let backlog: ProgressEvent[] | null = null;
    es.onopen = () => {
      backlog = [];
      setEvents([]);
      setOnline(true);
    };
    es.addEventListener("progress", (e) => {
      const event: ProgressEvent = JSON.parse((e as MessageEvent).data);
      if (backlog) backlog.push(event);
      else setEvents((xs) => [...xs, event]);
    });
    es.addEventListener("job", (e) => {
      if (backlog) {
        setEvents(backlog);
        backlog = null;
      }
      const now: Job = JSON.parse((e as MessageEvent).data);
      // Its tracks are being ID'd, again if there's a plan: that one is out of date once they are.
      if (now.stage === "analyse" && ACTIVE.includes(now.status)) setPlan(null);
      // A make that stopped: with which of its tracks are kept, as the page says what's left to make.
      if (now.stage === "render" && STOPPED.includes(now.status)) loadPlan().then(() => { if (!closed) setJob(now); });
      else setJob(now);
    });
    es.addEventListener("end", () => {
      es.close();
      if (!closed) loadPlan();
    });
    es.onerror = () => {
      // While the browser retries by itself (CONNECTING) the server is down; CLOSED means it refused the stream.
      if (es.readyState === EventSource.CONNECTING) setOnline(false);
      else if (!closed) {
        api.job(id).then(setJob).catch((err) => setError(problem(err)));
      }
    };
    return () => {
      closed = true;
      es.close();
    };
  }, [id, tick, loadPlan]);

  // Reconnecting replays the events from the start: until then there are none, rather than the last run's
  // (which a make just queued would read as its own tracks made).
  const reconnect = useCallback(() => {
    setEvents([]);
    setTick((t) => t + 1);
  }, []);
  return { job, events, plan, error, reconnect, setJob, setPlan, loadPlan };
}
