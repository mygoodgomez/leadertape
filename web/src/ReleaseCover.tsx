// A release's cover in Edit release info: the image its files are tagged with, and choosing another.

import { useRef, useState } from "react";
import { api, problem, type PlanRelease } from "./api";
import { BRACKETED, Brackets, Disc, Spinner, cx, help } from "./ui";

/** Choose release `release`'s cover: one kept with `api.keepCover` (its name), or null for the release's own. */
export type OnCover = (release: string, cover: string | null, before: string | null) => void;

/** The cover a release's files are tagged with, shown whole, with its size. Another is chosen with the file
 * dialog or by dropping an image on it: a JPEG or PNG is tagged as it is (not cropped or resized); another image
 * (an iPhone's HEIC, a WebP…) is made into one by the server. */
export function ReleaseCover({ jobId, release, onCover }: { jobId: string; release: PlanRelease; onCover: OnCover }) {
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [size, setSize] = useState<{ url: string; w: number; h: number } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const url = release.art_full_url;

  const take = async (files: FileList | null | undefined) => {
    if (busy) return;
    const file = files?.[0];
    if (!file) {
      setError("Drop the image file itself, from the Finder.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { name } = await api.keepCover(jobId, file);
      if (name !== release.cover) onCover(release.id, name, release.cover);
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  };
  const holdsFiles = (e: React.DragEvent) => e.dataTransfer.types.includes("Files");

  return (
    <div className="w-28 shrink-0">
      <div data-testid="cover-drop"
        onDragOver={(e) => { if (holdsFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setOver(true); } }}
        // Leaving for the image inside the box isn't leaving the box.
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); }}
        onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}
        className={cx("relative grid aspect-square w-28 place-items-center border bg-panel",
          over ? "border-dashed border-accent" : "border-ink")}>
        {url
          ? <img key={url} src={url} alt={`The cover of ${release.album || release.artist}`}
              onLoad={(e) => setSize({ url, w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              className="max-h-full max-w-full object-contain" />
          : <Disc bare className="size-3/5" />}
        {(over || busy) && (
          <span className="absolute inset-0 grid place-items-center bg-panel/85 text-xs text-ink">
            {busy ? <span>Adding<Spinner /></span> : "Drop to use"}
          </span>
        )}
      </div>
      {/* Its size; and, for one chosen here, Revert: back to the cover the release came with (if any). */}
      <div className="mt-1 flex h-5 items-center justify-between gap-2 text-xs text-mute">
        <span className="tabular truncate">{!url ? "None yet" : size?.url === url ? `${size.w} × ${size.h}` : ""}</span>
        {release.cover && (
          <button type="button" className={cx(BRACKETED, "shrink-0")} disabled={busy}
            {...help("Go back to the cover the release came with (from where its release info came from, or none)")}
            onClick={() => onCover(release.id, null, release.cover)}><Brackets>Revert</Brackets></button>
        )}
      </div>
      <button type="button" className={cx(BRACKETED, "mt-1 text-sm")} disabled={busy} onClick={() => input.current?.click()}
        {...help("Choose an image, or drop one on the cover: a JPEG or PNG is used as it is; another image is made into one")}>
        <Brackets>Change cover</Brackets>
      </button>
      <input ref={input} type="file" accept="image/*,.heic,.heif,.avif,.webp" hidden aria-label="Choose a cover image"
        onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      {error && <p className="mt-2 text-xs text-accent-ink">{error}</p>}
    </div>
  );
}
