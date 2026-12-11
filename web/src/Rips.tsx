// Rips: every rip, newest first, each with what it's doing or waiting for; or (`only: "review"`) just the ones
// waiting on you.

import { useCallback, useEffect, useState } from "react";
import { refreshActivity, ripName } from "./activity";
import { ACTIVE, api, problem, type Job } from "./api";
import { Cover, RemoveButton, Section, Spinner, StatusChip, when, yourTurn } from "./ui";

export function RipsPage({ only }: { only: "review" | null }) {
  const [all, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => api.jobs().then(setJobs).catch((e) => setError(problem(e))), []);
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  }, [refresh]);

  async function remove(j: Job) {
    setError(null);
    try {
      await api.remove(j.id);
    } catch (e) {
      setError(problem(e));
    }
    refresh();
    refreshActivity();
  }

  if (!all) return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;
  const jobs = only === "review" ? all.filter(yourTurn) : all;
  return (
    <>
      {error && <p className="mb-4 text-sm text-accent-ink">{error}</p>}
      <Section title={only === "review" ? "To review" : "Rips"} aside={`${jobs.length} rip${jobs.length === 1 ? "" : "s"}`} bodyClassName="p-0">
        {!jobs.length && only === "review" ? (
          <p className="px-4 py-6 text-sm text-mute">Nothing needs you. Everything else is done, or working by itself.</p>
        ) : !jobs.length ? (
          <p className="px-4 py-6 text-sm text-mute">None yet. <a href="#/" className="underline decoration-dotted underline-offset-4 hover:text-ink">Start one</a>: record a record, or drop a recording on New rip.</p>
        ) : (
          <ul className="divide-y divide-dotted divide-line-strong">
            {jobs.map((j, i) => <RipRow key={j.id} job={j} n={i + 1} onDelete={() => remove(j)} />)}
          </ul>
        )}
      </Section>
    </>
  );
}

function RipRow({ job: j, n, onDelete }: { job: Job; n: number; onDelete: () => void }) {
  const name = ripName(j);
  const busy = ACTIVE.includes(j.status) || j.status === "recording";
  return (
    <li className="flex items-center gap-1 pr-2 hover:bg-ink/[0.04]">
      <a href={`#/rip/${j.id}`} className="flex min-w-0 flex-1 items-center gap-4 py-2.5 pr-2 pl-4">
        <span className="tabular hidden w-6 shrink-0 text-xs text-faint sm:inline">{String(n).padStart(2, "0")}</span>
        <Cover url={j.art_url} className="size-10" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{name}</div>
          <div className="truncate text-xs text-mute">
            {when(j.created)}
            {j.tracks ? ` · ${j.tracks} track${j.tracks === 1 ? "" : "s"}` : ""}
            {j.to_check ? <span className="text-accent-ink"> · {j.to_check} thing{j.to_check === 1 ? "" : "s"} to check</span> : ""}
          </div>
        </div>
        <StatusChip job={j} />
      </a>
      {/* A running rip has to be stopped first; the others go to the Trash (Put Back restores them). */}
      {busy ? <span className="size-7 shrink-0" /> : (
        <RemoveButton label={`Delete ${name}`} onClick={onDelete}
          title={`Delete this rip. The rip and its recording go to the Trash; any files made stay where they are.`} />
      )}
    </li>
  );
}
