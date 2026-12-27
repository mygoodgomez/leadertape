// The report on a rip's files, in a modal: what was made and where, what to check, the tracks, and how the
// cleanup and loudness went. The server gathers it from the plan the files were made with, as it does for the
// Markdown file beside them, so the two say the same thing; the Markdown can be downloaded from here.

import { Fragment, useEffect, useState, type ReactNode } from "react";
import { Cover } from "./Cover";
import { num, signed } from "./format";
import { Modal, Part } from "./Modal";
import { reportMade, reportTitle } from "./reportHead";
import { api, problem, type Report, type ReportCleanup, type ReportRelease, type ReportTrack } from "./api";
import { wellOff } from "./tracks";
import { BRACKETED, Brackets, Button, Callout, cx, help, Icon, PathLine, Spinner, Tip, Warn } from "./ui";

/** The report, over the page. */
export function ReportModal({ jobId, open, onClose }: { jobId: string; open: boolean; onClose: () => void }) {
  return (
    <Modal open={open} onClose={onClose} title="Report" width="wide" footer={
      <>
        <a href={api.reportUrl(jobId)} download className={cx(BRACKETED, "text-sm")} {...help("The report as a Markdown file, as it is in the output folder")}>
          <Brackets>Save as Markdown</Brackets>
        </a>
        <Button onClick={onClose}>Close</Button>
      </>
    }>
      <ReportBody jobId={jobId} />
    </Modal>
  );
}

function ReportBody({ jobId }: { jobId: string }) {
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.report(jobId).then((r) => live && setReport(r)).catch((e) => live && setError(problem(e) ?? "The report couldn't be loaded."));
    return () => { live = false; };
  }, [jobId]);
  if (error) return <Warn>{error} The Markdown file can still be downloaded.</Warn>;
  if (!report) return <p className="flex items-center gap-2 text-sm text-mute"><Spinner /> Loading the report…</p>;
  return <ReportView report={report} />;
}

function ReportView({ report: r }: { report: Report }) {
  const first = r.releases[0], one = r.releases.length === 1;
  return (
    <div className="space-y-6 text-sm">
      <header className="flex items-center gap-4">
        <Cover url={first?.art_url ?? null} className="size-[58px]" />
        <div className="min-w-0 flex-1">
          <p className="flex min-w-0 items-baseline gap-3">
            <span className="truncate text-base font-bold">{reportTitle(r)}</span>
            {one && <span className="shrink-0 text-xs text-mute">{yearAndGenre(first)}</span>}
          </p>
          <p className="truncate text-mute">{reportMade(r)}</p>
          {/* Where the files were made: a record, not a way to them (they may have moved since). */}
          <p className="flex min-w-0 items-center gap-2" {...help(r.out_dir)}>
            <Icon name="folder" className="size-4 shrink-0" /><PathLine path={r.out_dir} />
          </p>
        </div>
      </header>

      {r.all_clear ? (
        <p className="flex items-start gap-3">
          <span className="grid size-5 shrink-0 place-items-center bg-ink text-paper"><Icon name="check" className="size-3.5" /></span>
          <span>{r.all_clear}</span>
        </p>
      ) : (
        <div className="space-y-3">
          {r.to_check.length > 0 && <Callout title="Check these"><List items={r.to_check} /></Callout>}
          {r.splits_to_check.length > 0 && <Callout title="Track changes to check"><List items={r.splits_to_check} /></Callout>}
        </div>
      )}

      <Part title="Tracks"><Tracks report={r} /></Part>

      {r.cleanup && <Part title="Cleanup and volume"><Cleanup cleanup={r.cleanup} tracks={r.tracks} /></Part>}

      {r.eq && <Part title="EQ"><p>{r.eq}, on every track.</p></Part>}

      {r.notes.length > 0 && <Part title="Notes"><List items={r.notes} /></Part>}

      {r.unrecorded.length > 0 && (
        <Part title="Tracks on these releases that weren't recorded"><List items={r.unrecorded} /></Part>
      )}

      <footer className="space-y-1 border-t border-line pt-3 text-xs text-mute">
        {r.closing.map((line) => <p key={line}>{line}</p>)}
      </footer>
    </div>
  );
}

function List({ items }: { items: string[] }) {
  return (
    <ul className="space-y-2">
      {items.map((text, i) => (
        <li key={i} className="flex gap-2">
          <span aria-hidden className="text-faint">–</span><span className="min-w-0 break-words">{text}</span>
        </li>
      ))}
    </ul>
  );
}

/** A small word in a quiet box: a format, "not cleaned"; `accent`, one to notice. */
function Chip({ children, accent = false }: { children: ReactNode; accent?: boolean }) {
  return (
    <span className={cx("inline-block shrink-0 border px-1 text-scale leading-4 whitespace-nowrap",
      accent ? "border-ink text-ink" : "border-faint text-mute")}>
      {children}
    </span>
  );
}

/** A table that scrolls sideways inside the modal when it's wider than the window, with its first column kept
 * in view. */
function Table({ head, children }: { head: ReactNode; children: ReactNode }) {
  return (
    <div className="-mx-4 overflow-x-auto px-4 sm:-mx-5 sm:px-5">
      <table className="w-full border-collapse text-left whitespace-nowrap">
        <thead>
          <tr className="border-b border-ink caps text-mute">{head}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

const TH = "px-2 pb-2 font-normal first:pl-0 last:pr-0";
const TD = "px-2 py-1.5 first:pl-0 last:pr-0";
/** The first column, kept in view as the rest scroll under it. */
const FIRST = "sticky left-0 z-[1] max-w-[22rem] truncate bg-panel";

function Th({ children, right = false, tip, className }: { children: ReactNode; right?: boolean; tip?: string; className?: string }) {
  return <th scope="col" className={cx(TH, right && "text-right", className)}><Tip tip={tip}>{children}</Tip></th>;
}

/** The track's file (its name without the extension, as there may be several), with its formats unless `bare`. */
function FileName({ t, bare = false }: { t: ReportTrack; bare?: boolean }) {
  const name = t.files[0] ? t.files[0].replace(/\.[^.]+$/, "") : `${t.artist} - ${t.title}`;
  return (
    <span className="flex min-w-0 items-center gap-2" {...help([t.folder, ...t.files].filter(Boolean).join("\n"))}>
      {t.folder && <span className="shrink-0 text-mute">{t.folder}/</span>}
      <span className="truncate">{name}</span>
      {!bare && t.formats.map((f) => <Chip key={f}>{f}</Chip>)}
    </span>
  );
}

const yearAndGenre = (rel: ReportRelease) => [rel.year, rel.genre].filter(Boolean).join(" // ") || "No year or genre";

function Tracks({ report: r }: { report: Report }) {
  return (
    <Table head={<>
      <Th className={FIRST}>File</Th>
      <Th>#</Th>
      <Th right tip="Where the track starts in the recording">Starts at</Th>
      <Th right>Length</Th>
      <Th right tip="Its length against the release's, where the release gives one">vs release</Th>
    </>}>
      {r.tracks.map((t, i) => {
        const rel = r.releases[t.release];
        // With several releases, each one's tracks under its heading (at each run of them, if they aren't together).
        const heading = r.releases.length > 1 && (i === 0 || r.tracks[i - 1].release !== t.release);
        return (
          <Fragment key={i}>
            {heading && (
              <tr>
                <td colSpan={5} className={cx("p-0", i > 0 && "pt-3")}>
                  <div className="sticky left-0 flex w-max items-center gap-3 py-2">
                    <Cover url={rel.art_url} className="size-9" />
                    <span className="min-w-0">
                      <span className="block font-medium">{rel.artist} – {rel.album}</span>
                      <span className="block text-xs text-mute">{yearAndGenre(rel)}</span>
                    </span>
                  </div>
                </td>
              </tr>
            )}
            <tr className="border-t border-line">
              <td className={cx(TD, FIRST)}><FileName t={t} /></td>
              <td className={cx(TD, "tabular text-mute")}>
                {t.position && <span className="text-ink">{t.position} </span>}
                {t.number ? `${t.number}/${rel.total || "?"}` : t.position ? "" : "?"}
              </td>
              <td className={cx(TD, "tabular text-right text-mute")}>{t.starts_at}</td>
              <td className={cx(TD, "tabular text-right")}>{t.length}</td>
              <td className={cx(TD, "text-right")}><VsRelease diff={t.vs_release} /></td>
            </tr>
          </Fragment>
        );
      })}
    </Table>
  );
}

const CLEANUP_TIPS = {
  removed: "The level of everything the cleanup took out, relative to the track.",
  repairs: "Short bursts the cleanup took out above 1 kHz: mostly clicks.",
  hits: "How many of those repairs were on drum hits. Many suggests the click repair is too strong: listen to what was removed to be sure.",
  hf: "How much the energy from 8 to 16 kHz changed: the cleanup taking out crackle, or the top end with it.",
  lf: "How much the energy from 40 to 60 Hz changed: the rumble filter at work. (Measured on left and right together, so mono bass, which only takes out what differs between them, doesn't show here.)",
};

function Cleanup({ cleanup: c, tracks }: { cleanup: ReportCleanup; tracks: ReportTrack[] }) {
  return (
    <div className="space-y-4">
      <List items={c.steps} />
      {c.measured && (
        <Table head={<>
          <Th className={FIRST}>File</Th>
          {c.cleaned && <>
            <Th right tip={CLEANUP_TIPS.removed}>Removed</Th>
            <Th right tip={CLEANUP_TIPS.repairs}>Repairs/min</Th>
            <Th right tip={CLEANUP_TIPS.hits}>On drum hits</Th>
            <Th right tip={CLEANUP_TIPS.hf}>8–16 kHz</Th>
            <Th right tip={CLEANUP_TIPS.lf}>40–60 Hz</Th>
          </>}
          {c.loud && <>
            <Th right>LUFS before → after</Th>
            <Th right>Gain</Th>
            <Th>Limiting</Th>
          </>}
          <Th right tip={`The true peak of the ${c.peak_format} file`}>{c.peak_format} true peak</Th>
        </>}>
          {tracks.map((t, i) => (
            <tr key={i} className="border-t border-line">
              <td className={cx(TD, FIRST)}><FileName t={t} bare /></td>
              {c.cleaned && (t.cleanup ? <>
                <td className={cx(TD, "tabular text-right")}>{num(t.cleanup.removed_db, 0)} dB</td>
                <td className={cx(TD, "tabular text-right")}>{Math.round(t.cleanup.repairs_per_min)}</td>
                <td className={cx(TD, "tabular text-right")}>{Math.round(t.cleanup.on_hits_pct)}%</td>
                <td className={cx(TD, "tabular text-right")}>{signed(t.cleanup.hf_change_db)} dB</td>
                <td className={cx(TD, "tabular text-right")}>{signed(t.cleanup.lf_change_db)} dB</td>
              </> : <td colSpan={5} className={TD}><Chip>not cleaned</Chip></td>)}
              {c.loud && <>
                <td className={cx(TD, "tabular text-right")}>
                  {t.lufs_before !== null && t.lufs_after !== null ? `${num(t.lufs_before)} → ${num(t.lufs_after)}` : "–"}
                </td>
                <td className={cx(TD, "tabular text-right")}>{signed(t.gain)} dB</td>
                <td className={TD}>
                  <span className="flex items-center gap-2">
                    {t.limiter ? <span>≈{num(t.limiting_db ?? 0)} dB <span className="text-mute">{t.limiter}</span></span> : <span className="text-mute">none</span>}
                    {t.cap_hit && <Chip accent>cap reached</Chip>}
                  </span>
                </td>
              </>}
              <td className={cx(TD, "tabular text-right")}>{t.true_peak !== null ? `${num(t.true_peak)} dBTP` : "–"}</td>
            </tr>
          ))}
        </Table>
      )}
    </div>
  );
}

/** A track's length against the release's: in orange when it's far enough off to be worth a look. */
function VsRelease({ diff }: { diff: number | null }) {
  if (diff === null) return <span className="text-mute">unknown</span>;
  return <span className={cx("tabular", wellOff(diff) ? "font-medium text-accent-ink" : "text-mute")}>{signed(diff)} s</span>;
}
