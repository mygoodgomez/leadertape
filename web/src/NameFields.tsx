// What the files and their folders are called, as blocks (nameBlocks.ts): for new rips in Settings, and for one rip in its
// review's inspector. A change is saved as it's made, unless the engine says it can't be: then why is under it.

import { useContext, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { api, type NameExampleResult, type OutputSettings } from "./api";
import { pathParts, pathText } from "./format";
import { blockName, isField, marksFor, moved, offered, readName, withBlock, withMark, without, withText, writeName, type Block, type Name } from "./nameBlocks";
import { Select } from "./Select";
import { Saves } from "./reviewSaves";
import { cx, help, Icon, Label, Row, Tip } from "./ui";

const TIP = "Side and number is A1; Track number, 01; Date recorded, the recording's. One with nothing to say, such as a "
  + "catalogue number the release hasn't got, drops out with the mark beside it.";
const FOLDER_TIP = " A / between two blocks makes a folder inside a folder.";

/** `stacked`: each name over its box, as there's room for in the review's inspector; else rows of Settings' grid. */
export function Names({ value, onChange, stacked = false, made, where }: {
  value: OutputSettings; onChange: (next: OutputSettings) => Promise<boolean>;      // whether it was saved
  stacked?: boolean;
  made?: string | null;       // what the saved names make of the rip's first track
  where?: string;             // the folder the files go in, so a change of it changes the example
}) {
  const [example, setExample] = useState<NameExampleResult | null>(null);
  const { name, setName, folder, setFolder, save } = useNames(value, onChange, setExample);
  const typed = writeName(name), typedFolder = writeName(folder);
  const formats = value.formats.join();
  useEffect(() => {
    const t = setTimeout(() => api.nameExample({ ...value, name: typed, folder: typedFolder }).then(setExample).catch(() => {}), 150);
    return () => clearTimeout(t);
  }, [typed, typedFolder, formats, where]); // eslint-disable-line react-hooks/exhaustive-deps
  const file = <NameBox label="File name" name={name} onType={setName} onChange={(n) => { setName(n); save({ name: n }); }} />;
  const folders = <NameBox label="Folder" folder name={folder} onType={setFolder} onChange={(n) => { setFolder(n); save({ folder: n }); }} />;
  if (stacked) {
    const changing = typed.trim() !== value.name || typedFolder.trim() !== value.folder;
    return (
      <div className="space-y-3">
        <div><Label className="mb-2"><Tip tip={TIP}>File name</Tip></Label>{file}</div>
        <div><Label className="mb-2"><Tip tip={TIP + FOLDER_TIP}>Folder</Tip></Label>{folders}</div>
        <p className={cx("text-xs break-words", example?.problem ? "text-ink" : "text-mute")} aria-live="polite">
          {example?.problem || (changing || !made
            ? example && <>Looks like: <span {...help(example.path)}>{pathText(example.path)}</span></>
            : <>First file: <span {...help(made)}>{pathText(made)}</span></>)}
        </p>
      </div>
    );
  }
  return (
    <>
      <Row label="File name" tip={TIP}>{file}</Row>
      <Row label="Folder" tip={TIP + FOLDER_TIP}>{folders}</Row>
      <Row label="Looks like">
        <p className="text-sm leading-8 break-words" aria-live="polite">
          {example && (example.problem || <LooksLike path={example.path} from={where ?? ""} />)}
        </p>
      </Row>
    </>
  );
}

/** A made-up file's path, from the folder the files go in: its own name stands out. */
function LooksLike({ path, from }: { path: string; from: string }) {
  const [before] = pathParts(from), [front, last] = pathParts(path);
  return <span className="text-mute" {...help(path)}>{front.startsWith(before) ? front.slice(before.length) : front}<strong className="text-ink">{last}</strong></span>;
}

/** The two names' blocks as they're being changed, and saving them: one save at a time, the last change last. What's saved
 * is read again only when it isn't what was asked for (an undo, or a default the server filled in), so the answer to one
 * save never puts back what's been changed since. `refused`: why a name can't be saved. */
function useNames(value: OutputSettings, onChange: (next: OutputSettings) => Promise<boolean>, refused: (why: NameExampleResult) => void) {
  const saves = useContext(Saves);
  const [name, setName] = useState(() => readName(value.name, false));
  const [folder, setFolder] = useState(() => readName(value.folder, true));
  const latest = useRef(value);
  latest.current = value;
  const asked = useRef({ name: value.name, folder: value.folder });                         // what was last sent
  const next = useRef<{ name: string; folder: string } | null>(null);                       // what's to be sent after that
  const going = useRef(false);
  const [answered, setAnswered] = useState(0);
  useEffect(() => {
    if (going.current) return;
    if (value.name !== asked.current.name) setName(readName(value.name, false));
    if (value.folder !== asked.current.folder) setFolder(readName(value.folder, true));
    asked.current = { name: value.name, folder: value.folder };
  }, [value.name, value.folder, answered]);
  /** Saves them, if they can be. Left empty, a name goes back to the default (the server fills it in). */
  const save = (change: { name?: Name; folder?: Name }) => {
    next.current = { name: writeName(change.name ?? name).trim(), folder: writeName(change.folder ?? folder).trim() };
    if (going.current) return;
    const saving = send();
    saves?.track(saving);   // Make waits for the name check too, before the save itself.
  };
  const send = async () => {
    going.current = true;
    let saved = true;
    while (next.current) {
      const names: { name: string; folder: string } = next.current, before = asked.current;
      next.current = null;
      if (names.name === before.name && names.folder === before.folder) continue;
      const to = { ...latest.current, ...names };
      const now = await api.nameExample(to).catch(() => null);
      if (next.current) continue;                                                            // changed again meanwhile
      if (now?.problem) { refused(now); saved = false; continue; }
      asked.current = names;
      saved = await onChange(to);
      if (!saved) asked.current = before;
    }
    going.current = false;
    setAnswered((n) => n + 1);
    return saved;
  };
  return { name, setName, folder, setFolder, save };
}

/** One name's blocks in a box, with the ones that can be added under it. A cross takes a block out; the mark between two is
 * a menu; dragging a block moves it, and so do the arrow keys on it. `onType`: words being typed, not to be saved yet. */
function NameBox({ label, name, folder = false, onType, onChange }: {
  label: string; name: Name; folder?: boolean; onType: (n: Name) => void; onChange: (n: Name) => void;
}) {
  const box = useRef<HTMLUListElement>(null);
  const [focus, setFocus] = useState<{ block: number } | null>(null);          // where the keyboard goes once it's drawn
  const [held, setHeld] = useState<number | null>(null);                        // the block being dragged
  const items = () => [...box.current!.querySelectorAll<HTMLElement>("[data-block]")];
  useLayoutEffect(() => {
    if (!focus) return;
    (items()[Math.min(focus.block, name.blocks.length - 1)]?.querySelector<HTMLElement>("input, button") ?? box.current)?.focus();
    setFocus(null);
  }, [focus]); // eslint-disable-line react-hooks/exhaustive-deps

  const takeOut = (n: number) => { onChange(without(name, n)); setFocus({ block: n }); };
  const onKey = (e: KeyboardEvent, n: number) => {
    if (e.target instanceof HTMLInputElement) return;                            // (typing in it)
    const to = e.key === "ArrowLeft" ? n - 1 : e.key === "ArrowRight" ? n + 1 : null;
    if (to !== null) {
      e.preventDefault();
      if (to < 0 || to >= name.blocks.length) return;
      onChange(moved(name, n, to));
      setFocus({ block: to });
    } else if (e.key === "Backspace" || e.key === "Delete") {
      e.preventDefault();
      takeOut(n);
    }
  };
  /** Dragged: it changes places with a neighbour once the pointer's past the neighbour's middle. */
  const hold = (e: PointerEvent, n: number) => {
    if (e.button !== 0 || (e.target as Element).closest("input, [data-cross]")) return;
    const from = { x: e.clientX, y: e.clientY }, was = name;
    let at = n, dragging = false, to = name;                                      // (`to` is what it's come to, drawn or not)
    const move = (e: globalThis.PointerEvent) => {
      if (!dragging && Math.hypot(e.clientX - from.x, e.clientY - from.y) < 4) return;
      dragging = true;
      const over = items().findIndex((el) => {
        const r = el.getBoundingClientRect();
        return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top - 6 && e.clientY <= r.bottom + 6;
      });
      setHeld(at);
      if (over < 0 || over === at) return;
      const r = items()[over].getBoundingClientRect(), middle = r.left + r.width / 2;
      if (over > at ? e.clientX < middle : e.clientX > middle) return;
      to = moved(to, at, over);
      onType(to);
      at = over;
      setHeld(at);
    };
    const done = (e: Event) => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", done);
      window.removeEventListener("pointercancel", done);
      setHeld(null);
      if (dragging && e.type === "pointercancel") onType(was);
      else if (at !== n) onChange(to);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", done);
    window.addEventListener("pointercancel", done);
  };

  const seen = new Map<string, number>();                                         // (a name may have the same block twice)
  const keyOf = (b: Block) => {
    const what = isField(b) ? b.field : " words", n = (seen.get(what) ?? 0) + 1;
    seen.set(what, n);
    return `${what} ${n}`;
  };
  return (
    <>
      <ul ref={box} role="group" aria-label={label} tabIndex={-1}
        className="flex min-h-10 flex-wrap items-center gap-y-1 border border-ink bg-panel px-1.5 py-1 outline-none">
        {name.blocks.map((b, n) => (
          <li key={keyOf(b)} className="flex items-center">
            {n > 0 && <MarkBetween mark={name.marks[n - 1]} folder={folder} before={blockName(name.blocks[n - 1])} after={blockName(b)}
              onChange={(m) => onChange(withMark(name, n - 1, m))} />}
            <span data-block="" onPointerDown={(e) => hold(e, n)} onKeyDown={(e) => onKey(e, n)}
              className={cx("flex h-7 items-center border border-ink text-sm select-none", isField(b) ? "bg-ink text-paper" : "bg-panel",
                held === n ? "cursor-grabbing outline-2 outline-offset-1 outline-accent" : "cursor-grab")}>
              {isField(b) ? (
                <button type="button" aria-description="Drag it, or press the left and right arrow keys, to move it. Delete takes it out."
                  className="h-full cursor-[inherit] pl-2">{blockName(b)}</button>
              ) : (
                <Words text={b.text} folder={folder} onType={(text) => onType({ ...name, blocks: name.blocks.map((was, i) => (i === n ? { text } : was)) })}
                  onDone={(text) => onChange(readName(writeName(withText(name, n, text)), folder))} />
              )}
              <button type="button" data-cross="" aria-label={`Take out ${blockName(b) || "the words"}`} onClick={() => takeOut(n)}
                className="grid h-full w-6 cursor-pointer place-items-center"><Icon name="close" className="size-3.5" /></button>
            </span>
          </li>
        ))}
      </ul>
      <div className="-ml-1 mt-2 flex flex-wrap gap-x-1 text-xs">
        {offered(name, folder).map((f) => (
          <Add key={f.field} what={f.name} onClick={() => onChange(withBlock(name, { field: f.field }))} />
        ))}
        <Add what="Your own words" onClick={() => { onType(withBlock(name, { text: "" })); setFocus({ block: name.blocks.length }); }} />
      </div>
    </>
  );
}

function Add({ what, onClick }: { what: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-label={`Add ${what}`}
      className="inline-flex h-small items-center gap-0.5 px-1 text-mute transition-colors hover:text-ink">
      <span aria-hidden>+</span>{what}
    </button>
  );
}

/** The mark between two blocks: a menu of the ones there are. */
function MarkBetween({ mark, folder, before, after, onChange }: {
  mark: string; folder: boolean; before: string; after: string; onChange: (mark: string) => void;
}) {
  return (
    <Select bare className="mx-1" label={`Between ${before} and ${after}`} value={mark} onChange={onChange}
      options={marksFor(mark, folder).map((m) => ({ value: m.text, label: m.name, note: m.text.trim() || undefined, short: m.text.trim() || (m.text ? "␣" : " ") }))} />
  );
}

/** Words of your own, typed in: kept as you leave them, or with Return. Escape puts back what was there. */
function Words({ text, folder, onType, onDone }: { text: string; folder: boolean; onType: (text: string) => void; onDone: (text: string) => void }) {
  const was = useRef(text);
  return (
    <input value={text} aria-label={folder ? "Your own words in the folder's name" : "Your own words in the file's name"} spellCheck={false} autoComplete="off"
      onFocus={() => { was.current = text; }} onChange={(e) => onType(e.target.value)}
      onBlur={(e) => onDone(e.target.value.trim() === was.current.trim() ? was.current : e.target.value.trim())}
      onKeyDown={(e) => {
        const input = e.currentTarget;
        if (e.key === "Escape") {
          e.preventDefault();
          input.value = was.current;
        }
        if (e.key === "Enter" || e.key === "Escape") input.blur();
      }}
      style={{ width: `${Math.max(text.length, 3) + 1}ch` }}
      className="ml-1.5 h-5 cursor-text bg-transparent text-sm outline-none focus:border-b focus:border-accent" />
  );
}
