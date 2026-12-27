// A file's or a folder's name as blocks: what each is (an artist, a year, some words of your own) and the mark between one
// and the next. What's saved is a template, "{artist} - {title}", as it always was; the blocks are only a way to change it.
// Read into blocks and written back, a template nobody changed is the same, letter for letter.

/** What a name can have in it, as the engine's fields (output.FIELDS) and what the page calls them, in the order they're
 * offered. `inFolder`: also for a folder, which is for a release, not one of its tracks. */
export const FIELDS: { field: string; name: string; inFolder: boolean }[] = [
  { field: "artist", name: "Artist", inFolder: false },
  { field: "title", name: "Title", inFolder: false },
  { field: "album", name: "Album", inFolder: true },
  { field: "album_artist", name: "Album artist", inFolder: true },
  { field: "label", name: "Label", inFolder: true },
  { field: "catno", name: "Cat. number", inFolder: true },
  { field: "year", name: "Year", inFolder: true },
  { field: "genre", name: "Genre", inFolder: true },
  { field: "position", name: "Side and number", inFolder: false },
  { field: "number", name: "Track number", inFolder: false },
  { field: "total", name: "Number of tracks", inFolder: true },
  { field: "date", name: "Date recorded", inFolder: true },
];
const NAMES = new Map(FIELDS.map((f) => [f.field, f.name]));

/** The marks there are to choose from between two blocks. A template from before may have others: they stay as they are. */
export const MARKS: { text: string; name: string; inFolder?: boolean }[] = [
  { text: " - ", name: "Dash" }, { text: " ", name: "Space" }, { text: ". ", name: "Dot" }, { text: "_", name: "Underscore" },
  { text: ", ", name: "Comma" }, { text: "/", name: "A folder inside it", inFolder: true }, { text: "", name: "Nothing" },
];

export type Block = { field: string } | { text: string };
/** `marks[n]` is between `blocks[n]` and the one after it. */
export type Name = { blocks: Block[]; marks: string[] };

const FIELD = /\{(\w*)\}/g;
const MARK = String.raw`\s*[-–—_.,;:|·~+#/\\]\s*|\s+`;
const MARK_BEFORE = new RegExp(`^(?:${MARK})`), MARK_AFTER = new RegExp(`(?:${MARK})$`);
const FOLDER = /(\s*[/\\]+\s*)/;

export const isField = (b: Block): b is { field: string } => "field" in b;

/** What a block says: "Album artist", or its own words. */
export function blockName(b: Block): string {
  return isField(b) ? NAMES.get(b.field)! : b.text;
}

/** A template as blocks. Text that's only a mark is the mark between its neighbours; any other is a block, with the mark at
 * either end of it taken off, if there's a block there. Something in braces that isn't a field is text. In a folder's name,
 * a "/" is always a mark. */
export function readName(template: string, folder: boolean): Name {
  const blocks: Block[] = [], marks: string[] = [];
  const add = (b: Block, mark: string) => {
    if (blocks.length) marks.push(mark);
    blocks.push(b);
  };
  // The text up to the next field (or the end), and the field.
  const parts: { text: string; field: string | null }[] = [];
  let from = 0;
  for (const m of template.matchAll(FIELD)) {
    if (!NAMES.has(m[1])) continue;
    parts.push({ text: template.slice(from, m.index), field: m[1] });
    from = m.index + m[0].length;
  }
  parts.push({ text: template.slice(from), field: null });
  for (const { text, field } of parts) {
    let mark = "", rest = text;
    if (blocks.length && field !== null && isMark(rest)) {
      mark = rest;
      rest = "";
    }
    if (blocks.length && rest) {
      const before = rest.match(MARK_BEFORE)?.[0] ?? "";
      if (before.length < rest.length) [mark, rest] = [before, rest.slice(before.length)];
    }
    let after = field === null ? "" : rest.match(MARK_AFTER)?.[0] ?? "";
    if (after.length === rest.length) after = "";
    rest = rest.slice(0, rest.length - after.length);
    if (rest) {
      // ("Vinyl/Techno": two blocks, and the folder mark between them.)
      const pieces = folder ? rest.split(FOLDER) : [rest];
      if (pieces.some((p, n) => n % 2 === 0 && !p)) pieces.splice(0, pieces.length, rest);
      for (let n = 0; n < pieces.length; n += 2) add({ text: pieces[n] }, n ? pieces[n - 1] : mark);
      mark = after;
    }
    if (field !== null) add({ field }, mark);
  }
  return { blocks, marks };
}

function isMark(text: string): boolean {
  return text === "" || text.match(MARK_BEFORE)?.[0] === text;
}

/** The template the blocks make. */
export function writeName({ blocks, marks }: Name): string {
  return blocks.map((b, n) => (n ? marks[n - 1] : "") + (isField(b) ? `{${b.field}}` : b.text)).join("");
}

/** The fields to offer: those it hasn't got. */
export function offered({ blocks }: Name, folder: boolean): typeof FIELDS {
  const has = new Set(blocks.map((b) => isField(b) && b.field));
  return FIELDS.filter((f) => !has.has(f.field) && (!folder || f.inFolder));
}

/** One more block, at the end, after a dash. */
export function withBlock({ blocks, marks }: Name, block: Block): Name {
  return { blocks: [...blocks, block], marks: blocks.length ? [...marks, " - "] : marks };
}

/** Without block `n`: the mark before it goes with it (the first one's, the mark after it), as a field with no value does in
 * a file's name, and so do brackets around it. */
export function without(name: Name, n: number): Name {
  const { blocks, marks } = name;
  const text = (i: number) => { const b = blocks[i]; return b && !isField(b) ? b.text : null; };
  const bracketed = marks[n - 1] === "" && marks[n] === "" && [text(n - 1), text(n + 1)].join("");
  const from = bracketed === "[]" || bracketed === "()" ? n - 1 : n, to = from === n ? n + 1 : n + 2;
  const mark = Math.max(0, from - 1);
  return {
    blocks: [...blocks.slice(0, from), ...blocks.slice(to)],
    marks: [...marks.slice(0, mark), ...marks.slice(mark + (to - from))],
  };
}

/** With another mark after block `n`. */
export function withMark({ blocks, marks }: Name, n: number, mark: string): Name {
  return { blocks, marks: marks.map((m, i) => (i === n ? mark : m)) };
}

/** With block `n` saying `text`. Nothing: without it. */
export function withText(name: Name, n: number, text: string): Name {
  return text.trim() ? { blocks: name.blocks.map((b, i) => (i === n ? { text } : b)), marks: name.marks } : without(name, n);
}

/** Block `n` moved to where block `to` is. The marks stay where they are, between whatever's on either side of them. */
export function moved({ blocks, marks }: Name, n: number, to: number): Name {
  const rest = blocks.filter((_, i) => i !== n);
  return { blocks: [...rest.slice(0, to), blocks[n], ...rest.slice(to)], marks };
}

/** The marks to choose from, with the one that's there, if it's another. */
export function marksFor(mark: string, folder: boolean): { text: string; name: string }[] {
  const all = MARKS.filter((m) => folder || !m.inFolder);
  return all.some((m) => m.text === mark) ? all : [{ text: mark, name: `“${mark.trim() || mark}”` }, ...all];
}
