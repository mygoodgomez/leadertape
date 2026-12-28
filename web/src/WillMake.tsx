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
    <section aria-label="This rip will make" className="@container mt-[18px]">
      <div className="flex h-[56px] border border-ink bg-panel">
        <p className="flex w-[8.5rem] shrink-0 items-center px-3.5 caps text-mute @4xl:w-auto">This rip will make</p>
        <Select cell label="Audio Format" className={cx(cell, "w-[10.5rem] shrink-0 @4xl:w-[13rem]")} value={now.format} options={formats(settings)}
          onChange={(format) => onChoose(choose(settings, chosen, { format }))} />
        <Select cell label="Cleanup" className={cx(cell, "w-[8rem] shrink-0 @4xl:w-[10rem]")} value={now.clean} options={cleanups(settings)}
          onChange={(clean) => onChoose(choose(settings, chosen, { clean }))} />
        <Select cell label="Volume" className={cx(cell, "w-[9rem] shrink-0 @4xl:w-[11.5rem]")} value={now.volume} options={volumes(settings)}
          onChange={(volume) => onChoose(choose(settings, chosen, { volume }))} />
        {/* (Where this rip's own folder would be chosen, once the engine can keep one: until then it's Settings'.) */}
        <div className={cx(cell, "flex min-w-0 flex-1 flex-col justify-center gap-0.5 px-3.5")}>
          <span className="caps text-mute">Output Folder</span>
          <span className="truncate text-sm font-medium" {...help(settings.files_folder)}>{pathText(settings.files_folder)}</span>
        </div>
      </div>
    </section>
  );
}
