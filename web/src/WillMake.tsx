// New rip's strip, "This rip will make": the audio format, cleanup, volume and folder, each with its value. The first three
// open a menu of what there is to choose, for this rip only. What each says and sends is choices.ts's.

import type { AppSettings } from "./api";
import { choose, cleanups, formats, volumes, willMake, type Chosen } from "./choices";
import { pathText } from "./format";
import { Select } from "./Select";
import { cx, help } from "./ui";

export function WillMake({ settings, chosen, onChoose }: {
  settings: AppSettings; chosen: Chosen; onChoose: (chosen: Chosen) => void;
}) {
  const now = willMake(settings, chosen);
  const cell = "border-l border-line";
  return (
    <section aria-label="This rip will make" className="@container mt-5">
      <div className="flex h-[56px] border border-ink bg-panel">
        <p className="flex w-32 shrink-0 items-center px-4 caps text-mute @4xl:w-auto">This rip will make</p>
        <Select cell label="Audio Format" className={cx(cell, "w-40 shrink-0 @4xl:w-48")} value={now.format} options={formats(settings)}
          onChange={(format) => onChoose(choose(settings, chosen, { format }))} />
        <Select cell label="Cleanup" className={cx(cell, "w-30 shrink-0 @4xl:w-38")} value={now.clean} options={cleanups(settings)}
          onChange={(clean) => onChoose(choose(settings, chosen, { clean }))} />
        <Select cell label="Volume" className={cx(cell, "w-34 shrink-0 @4xl:w-44")} value={now.volume} options={volumes(settings)}
          onChange={(volume) => onChoose(choose(settings, chosen, { volume }))} />
        {/* (Where this rip's own folder would be chosen, once the engine can keep one: until then it's Settings'.) */}
        <div className={cx(cell, "flex min-w-0 flex-1 flex-col justify-center gap-0.5 px-4")}>
          <span className="caps text-mute">Output Folder</span>
          <span className="truncate text-sm font-medium" {...help(settings.files_folder)}>{pathText(settings.files_folder)}</span>
        </div>
      </div>
    </section>
  );
}
