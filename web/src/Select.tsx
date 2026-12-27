// One of a list, chosen from a box that opens.

import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { cx, Icon } from "./ui";

export interface Choice<T> {
  value: T;
  label: string;
  note?: string;           // after the label in the list: "the Mac's default input"
  short?: string;          // on the closed box, when it's shorter than the label
  does?: string;           // under the label in the list: what it does, in a line
}

/** One of a list, in an ink box with a chevron; the list opens under it with a tick on the one chosen, as a
 * Mac's pop-up button does. Arrows, Home and End move through it, Enter or Space chooses, Esc closes it.
 * `repick`: choosing the one shown says so too (for a value that's only shown, until it's chosen).
 * `cell`: a cell of a strip, its name over what's chosen, and the list opens over it, as the strip is at the page's foot. */
export function Select<T extends string | number>({ label, value, options, onChange, placeholder = "", disabled, className,
  repick = false, cell = false, bare = false }: {
  label: string; value: T | null; options: Choice<T>[]; onChange: (v: T) => void; placeholder?: string;
  disabled?: boolean; className?: string; repick?: boolean; cell?: boolean; bare?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [atWas, setAt] = useState(0);                    // the option the keyboard (or the pointer) is on...
  const at = Math.max(0, Math.min(atWas, options.length - 1));      // ...of those there are now
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const rested = useRef("");                             // where the pointer last was over the list
  const chosen = options.findIndex((o) => o.value === value);
  useEffect(() => {
    if (!open) return;
    list.current?.focus();
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("pointerdown", away);
    return () => window.removeEventListener("pointerdown", away);
  }, [open]);
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);
  useEffect(() => {
    if (open) document.getElementById(`${id}-${at}`)?.scrollIntoView({ block: "nearest" });
  }, [open, at, id]);
  // A cell's list starts at the cell's left, or ends at its right where that would run out of the window.
  useLayoutEffect(() => {
    const el = list.current;
    if (el && cell && el.getBoundingClientRect().right > window.innerWidth - 6) { el.style.left = "auto"; el.style.right = "-1px"; }
  }, [open, cell]);
  const show = () => {
    setAt(Math.max(0, chosen));
    setOpen(true);
  };
  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  const pick = (i: number) => {
    close();
    if (options[i] && (i !== chosen || repick)) onChange(options[i].value);
  };
  const onListKey = (e: KeyboardEvent) => {
    const last = options.length - 1;
    const to = ({ ArrowDown: Math.min(at + 1, last), ArrowUp: Math.max(at - 1, 0), Home: 0, End: last } as Record<string, number>)[e.key];
    if (to !== undefined) {
      e.preventDefault();
      setAt(to);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pick(at);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === "Tab") {
      setOpen(false);
    }
  };
  const current = options[chosen];
  return (
    <div ref={box} className={cx("relative min-w-0", className)}>
      <button ref={button} type="button" role="combobox" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        aria-controls={open ? id : undefined} disabled={disabled} onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={(e) => {
          if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) {
            e.preventDefault();
            show();
          }
        }}
        className={cell ? cx("flex h-full w-full flex-col justify-center gap-0.5 py-2 pr-2.5 pl-3.5 text-left transition-colors",
          open ? "bg-ink text-paper" : "hover:bg-hover")
          : bare ? cx("grid h-small min-w-4 place-items-center px-1 text-sm transition-colors", open ? "bg-hover" : "hover:bg-hover")
          : cx("flex h-control w-full items-center justify-between gap-2 border bg-panel pr-2 pl-2.5 text-left text-sm transition-colors",
          disabled ? "cursor-not-allowed border-dashed border-faint text-mute" : open ? "border-ink bg-hover" : "border-ink hover:bg-hover")}>
        {cell && <span className={cx("caps", open ? "text-mute-on-ink" : "text-mute")}>{label}</span>}
        <span className={cell ? "flex w-full items-center justify-between gap-2 text-sm font-medium" : "contents"}>
          <span className={cx("truncate", !current && "text-mute")}>{current ? current.short ?? current.label : placeholder}</span>
          {!bare && <Icon name="chevron" className={cx("size-3.5 shrink-0", cell && !open && "rotate-180")} />}
        </span>
      </button>
      {open && (
        <ul ref={list} id={id} role="listbox" aria-label={label} tabIndex={-1} onKeyDown={onListKey}
          onPointerEnter={(e) => { rested.current = `${e.clientX} ${e.clientY}`; }}
          onPointerMove={(e) => { rested.current = `${e.clientX} ${e.clientY}`; }}
          aria-activedescendant={options.length ? `${id}-${at}` : undefined}
          className={cx("absolute z-30 w-max max-w-[min(26rem,80vw)] min-w-full overflow-y-auto border border-ink bg-panel outline-none",
            cell ? "bottom-full -left-px max-h-96" : "top-full left-0 max-h-64 py-1 shadow-[2px_2px_0_var(--ink)]")}>
          {options.map((o, i) => (
            <li key={String(o.value)} id={`${id}-${i}`} role="option" aria-selected={i === chosen}
              // (Only when it moves: a list opened or scrolled with the keys, under a pointer resting there, keeps its place.)
              onPointerMove={(e) => { if (`${e.clientX} ${e.clientY}` !== rested.current) setAt(i); }} onClick={() => pick(i)}
              className={cx("flex items-start gap-1.5 pr-3 pl-2 text-sm", cell ? "py-2 [&+&]:border-t [&+&]:border-line" : "py-1.5",
                i === at && "bg-hover")}>
              <span className="w-4 shrink-0">{i === chosen && <Icon name="check" className="size-3.5 translate-y-0.5" />}</span>
              <span className={cx("min-w-0", i === chosen ? "font-bold" : cell && "font-medium")}>
                {o.label}{o.note && <span className="font-normal text-mute"> <span className="text-faint">//</span> {o.note}</span>}
                {o.does && <span className="block text-xs font-normal text-mute">{o.does}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
