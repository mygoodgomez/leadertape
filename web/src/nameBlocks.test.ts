import { describe, expect, it } from "vitest";
import { blockName, isField, marksFor, moved, offered, readName, withBlock, withMark, without, withText, writeName, type Name } from "./nameBlocks";

/** As it looks in the box: [Artist] and "words", with the marks between them as they're saved. */
const seen = ({ blocks, marks }: Name) =>
  blocks.map((b, n) => (n ? marks[n - 1] : "") + (isField(b) ? `[${blockName(b)}]` : `"${b.text}"`)).join("");
const file = (t: string) => readName(t, false), folder = (t: string) => readName(t, true);

describe("a template as blocks", () => {
  it("has a block for each field, and the marks between them", () => {
    expect(seen(file("{artist} - {title}"))).toBe("[Artist] - [Title]");
    expect(seen(folder("{album_artist} - {album}"))).toBe("[Album artist] - [Album]");
    expect(seen(file("{number}. {title}_{year}, {genre} {label}"))).toBe("[Track number]. [Title]_[Year], [Genre] [Label]");
    expect(seen(file("{position}{title}"))).toBe("[Side and number][Title]");
    expect(seen(folder("{label}/{album}"))).toBe("[Label]/[Album]");
    expect(seen(file("{date} {total}"))).toBe("[Date recorded] [Number of tracks]");
  });
  it("has any other text as a block of its own", () => {
    expect(seen(file("Vinyl - {artist}"))).toBe('"Vinyl" - [Artist]');
    expect(seen(file("{artist} at home - {title}"))).toBe('[Artist] "at home" - [Title]');
    expect(seen(file("{title} (vinyl)"))).toBe('[Title] "(vinyl)"');
    expect(seen(folder("{album} [{catno}]"))).toBe('[Album] "["[Cat. number]"]"');
    expect(seen(folder("Vinyl/Techno/{label}"))).toBe('"Vinyl"/"Techno"/[Label]');
    expect(seen(file("#{number}"))).toBe('"#"[Track number]');                       // (nothing before it to be a mark of)
    expect(seen(file("{title} -"))).toBe('[Title]" -"');                             // (nor after it)
    expect(seen(file("{artsit} - {title}"))).toBe('"{artsit}" - [Title]');           // (no such field)
    expect(seen(file("Side A"))).toBe('"Side A"');
  });
  it("is nothing for an empty one", () => {
    expect(file("")).toEqual({ blocks: [], marks: [] });
  });
  it("is written back letter for letter", () => {
    for (const t of ["", "{artist} - {title}", "{album_artist} - {album}", "{album_artist}/{album} [{catno}]", "{label} / {catno}  –  {album}",
      "Vinyl - {artist}", " {artist}  {title} ", "{number}.{title}", "{artsit} - {title}", "{} {title} {", "{title} - - {artist}",
      "a//b/{album}", "/{album}", "{album}/", "{artist} feat. nobody, ever: {title}!", "–", "../{album}\\{year}", "{title}{title}"]) {
      for (const inFolder of [false, true]) {
        const name = readName(t, inFolder);
        expect(writeName(name)).toBe(t);
        expect(name.marks).toHaveLength(Math.max(0, name.blocks.length - 1));
      }
    }
  });
});

describe("changing it", () => {
  const now = file("{artist} - {title}. {year}");
  it("adds a block at the end, after a dash", () => {
    expect(writeName(withBlock(now, { field: "label" }))).toBe("{artist} - {title}. {year} - {label}");
    expect(writeName(withBlock(file(""), { field: "title" }))).toBe("{title}");
  });
  it("takes one out with the mark before it, or after the first", () => {
    expect(writeName(without(now, 0))).toBe("{title}. {year}");
    expect(writeName(without(now, 1))).toBe("{artist}. {year}");
    expect(writeName(without(now, 2))).toBe("{artist} - {title}");
    expect(writeName(without(file("{title}"), 0))).toBe("");
  });
  it("takes the brackets around one with it", () => {
    expect(writeName(without(folder("{album_artist}/{album} [{catno}]"), 3))).toBe("{album_artist}/{album}");
    expect(writeName(without(folder("[{catno}] {album}"), 1))).toBe("{album}");
    expect(writeName(without(folder("({year}) - {album}"), 1))).toBe("{album}");
  });
  it("changes a mark, moves a block, and changes its words", () => {
    expect(writeName(withMark(now, 0, "_"))).toBe("{artist}_{title}. {year}");
    expect(writeName(moved(now, 2, 0))).toBe("{year} - {artist}. {title}");
    expect(writeName(moved(now, 0, 1))).toBe("{title} - {artist}. {year}");
    expect(writeName(withText(file("Vinyl - {artist}"), 0, "Records"))).toBe("Records - {artist}");
    expect(writeName(withText(file("Vinyl - {artist}"), 0, " "))).toBe("{artist}");
  });
});

describe("what's offered", () => {
  it("is the fields it hasn't got, only the release's for a folder", () => {
    expect(offered(file("{artist} - {title}"), false).map((f) => f.name)).toEqual(
      ["Album", "Album artist", "Label", "Cat. number", "Year", "Genre", "Side and number", "Track number", "Number of tracks", "Date recorded"]);
    expect(offered(folder("{album_artist} - {album}"), true).map((f) => f.name)).toEqual(
      ["Label", "Cat. number", "Year", "Genre", "Number of tracks", "Date recorded"]);
  });
  it("has the mark that's there, if it's one of its own", () => {
    expect(marksFor(" - ", false).map((m) => m.name)).toEqual(["Dash", "Space", "Dot", "Underscore", "Comma", "Nothing"]);
    expect(marksFor("/", true).map((m) => m.name)).toContain("A folder inside it");
    expect(marksFor(" – ", false)[0]).toEqual({ text: " – ", name: "“–”" });
  });
});
