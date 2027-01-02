# Leadertape design system


How the app looks, and why. The rules come first, then what each part is for, then every value.


Two inks on dotted paper: black, and a signal orange. Square, flat, one monospaced typeface, drawn in whole pixels. Dark mode is the same drawing with the paper turned over. It should feel like a good piece of studio gear: everything labelled, nothing decorated, and the one light that’s on means something.

If a page needs a colour, a size or a button that isn’t here, change the system first and then the page.

## Orange is a signal

`accent` means **live, now, or look here**. Nothing else is orange, which is why it works.

| You see | It means |
|---|---|
| A solid orange button | Record, which starts something live |
| An orange square with a dot | It’s recording |
| A blinking lamp | It’s recording, in the title bar or a window’s corner |
| An orange line or bar | Where it’s got to: the playhead, progress, the step you’re on |
| An orange square with an icon | Look at this |
| Hazard tape | Something failed, or pressing this takes something away |
| An orange edge | You’re here: the field you’re typing in, what the keyboard is on, the start or end you’ve selected, a rip that’s working |

- What sits on orange is `on-accent`, which is white. **Never black.**
- Only signs and large bold words go on orange. Small text goes beside it, in `ink`.
- A sentence is never orange. A short figure can be, in `accent-ink`: “+53 s”.
- Nothing turns orange because you pointed at it.
- The one red, `clip`, belongs to the meters.

## Black means it’s yours to press

Solid `ink` is the next thing to do: the Primary button, a rip that’s waiting for you, the choice that’s on. An `ink` outline can be pressed. No outline can still be pressed if it’s in brackets or underlined.

Text is `ink`. Second-rank text is `mute`. `faint` is for drawing only: brackets, slashes, dashed edges.

## One look for one job

The same kind of action looks the same on every page. Pick the button by what it does, never by how it would balance the layout. Button has the six kinds, and ButtonBar says where they go.

Anything that throws something away has a trash can and hazard tape, and sits at the left, away from the button you press most.

## Shape says it too

Never let colour do a job alone. “Recording” and “Failed” both use orange, but one is a square with a dot and the other is striped. Someone who can’t see orange can still tell them apart, and so can someone glancing over from the turntable.

## Type

JetBrains Mono for everything. Most of the app is `text-sm`. Labels are `caps`. A page has at most one line of `text-lg` or bigger.

`text-readout` is for the recording page only, because that’s the one page read from across the room.

Bold is for the name of what a row or a notice is about. Figures use equal widths so they line up. Two facts on a line are divided by `//`: “25:46 // 48 kHz”.

## Space

Everything is a multiple of 4px, set in px and not by the size of the text, so a gap is whole pixels. `space-3` between buttons, `space-5` at a window’s sides and between two windows, `space-6` around a page. The dots on the paper are 16px apart.

No rounded corners. No gradients, no blur, no shadow except the hard `menu` one under a menu or a balloon.

## Movement

Things move in hard steps, like a counter, and never fade or slide. A recording light blinks. A spinner turns through eight braille characters. When someone has asked their Mac for less motion, all of it holds still.

## Covers

Album art is dithered to `ink` on `panel`, in square pixels. A rip with no cover gets a drawing of a record, and it turns while it’s recording.

## Words

- Plain and short. Say what happened, then what to do: “Too loud: it clipped 14 times. Turn the gain down about 6 dB, then start this side again.”
- Say a thing once, in the place it’s about.
- Name a button in curly quotes: press “Stop”.
- Use the app’s own words: a *recording*, *release info*, *ID tracks*, a track’s *start* and *end*, a *rip*.
- Give a difference in seconds: “53 s longer than the release”.
- Say “MP3s” only when every file is one. Otherwise, “files”.
- Good news is worth writing down: “Turntable speed: right, within 0.01%”.

## Icons and the mark

The icons are one small set on a 16-unit grid. No emoji. The mark is half a record turning into level bars, drawn in pixels, so show it at a multiple of 16px. Its label is `accent`, and the rest is `ink`.

## Reading it

Text is at least 4.5:1 on what’s behind it, in light and dark, and anything drawn that carries meaning is at least 3:1. Two places miss on purpose, and *What's settled*, at the end, says why.

# The parts


## Button

What a button does decides how it looks, on every page. There are six kinds.

| Kind | Looks like | Use it for |
|---|---|---|
| Primary | Solid `ink` | What the page is for next: ID tracks, Make 4 MP3s, Show files. Also Stop. One to a page |
| Record | Solid `accent`, `on-accent` words and dot | Record, and nothing else in the app |
| Secondary | An `ink` outline on `panel` | Anything else that does something: Next record, Select, Monitor |
| Quiet | `[ In brackets ]`, no box | Going back, cancelling, small things inside a window |
| Takes something away | Quiet, with a trash can. Hazard tape comes up under it when you point at it | Delete rip, Start again |
| Really does it | An outline with hazard tape down its side | The button that carries it out: Delete in the question, Start side A again in the warning |

**How they answer.** Under the pointer a button turns over: `ink` becomes `panel`, `panel` becomes `ink`. A quiet one keeps still and its brackets go from `faint` to `ink`. Pressed, it goes down one pixel. Off, its edge is dashed and its words are `mute`. On, it stays `ink`. Nothing turns orange because you pointed at it.

**Sizes.** `size-control` tall with `space-3` at each side. `size-small` inside a row or a window’s title. Record is `size-record` tall, in `text-lg`.

**Words.** A verb first, then what it does it to: “Make 4 MP3s”, “Use FER004 instead”, “Stop, keep 2 files”. An arrow, →, only when it takes you to the next page.

**Do**
- Use Quiet for anything ⌘Z puts back. It isn’t being thrown away.
- A button’s key is over its corner while ⌘ is held. On the recording page it’s always there, in a box after the words, because that page is used from the turntable.

**Don’t**
- Put a second Primary beside the first. If two things matter equally, neither is Primary.
- Use orange for a button because it’s important. It would look like it records.

## ButtonBar

The bar at the foot of a page, where its buttons go. Leaving and throwing away are at the left, going on is at the right.

- **Left:** what backs out or takes something away. Cancel, Start again, Delete rip.
- **Right:** what goes on, quietest first, with the Primary last. Your hand learns that the next step is always in the same corner.
- **Between:** at most one short line about the button at the right, such as “2 to check”.

The bar is `size-foot` tall, `panel`, with an `ink` line over it and `space-4` between things. In a question (see Modal), both buttons are at the right: Cancel, then the one that does it.

**Don’t** put Delete or Start again beside Stop or the Primary. You press Stop at the end of every record, so whatever is beside it gets pressed by accident.

## IconButton

A button that is only an icon, for the few things everyone knows by sight: play, pause, close, refresh, zoom.

- In a box where it’s a control of its own, like Play. It turns over like any button.
- On its own, in `mute`, where it’s a small extra beside something else. It goes to `ink` under the pointer.
- Give each one a name for a screen reader and a help balloon.

**Don’t** use an icon alone for anything that changes or removes work. That needs words.

## Chip

One or two words in a box that say what state a rip or a track is in. You can tell them apart by shape alone, without reading them or seeing orange.

| Looks like | Means |
|---|---|
| Solid `ink` | It’s your turn: Ready to review, Needs release info |
| An `accent` square with an `on-accent` dot | It’s recording now |
| An `accent` edge and a spinner | It’s working by itself |
| An `ink` edge | Done |
| A dashed edge, `mute` words | Waiting, or stopped by you |
| Hazard tape at its end | It failed |

`size-small` tall, in `caps`, with `space-2` at each side.

**Do** leave the label off a finished rip in the sidebar. Most rips are finished, and silence is easier to scan.

**Don’t** make a new one for a detail such as “edited”. That’s a Tag: `text-scale` in `mute`, with a `faint` edge.

## Callout

A notice on the page. Orange says where to look, `ink` says what’s wrong.

There are four, from loud to quiet:

1. **Something failed:** a strip of hazard tape over a Sign, then what failed.
2. **Look at this:** a Sign at the left, what’s wrong in bold, what to do about it under that, and the button that does it at the right.
3. **Just so you know:** a box with a `faint` edge and no sign. Waiting is one of these. Nothing is wrong, so nothing is orange.
4. **In a line:** the warning triangle in `accent-ink` and the words in `ink`, on the row that has the problem.

**Do**
- Put the button that fixes it inside the notice.
- Say it once, in the place it’s about. A long track is flagged on its own row, not at the top of the page as well.

**Don’t**
- Write the sentence in orange, or on orange.
- Use a loud one for something that sorts itself out.

## Sign

A square with one icon in it, beside the words it’s about.

- **`accent` with an `on-accent` icon:** look at this. The icon is always white, never black.
- **`ink` with a tick:** it’s right.
- **A dashed edge with a question mark:** there’s nothing to check it against.

Always 36px. A bigger one shouts, and the words beside it already say how much it matters.

**Don’t**

- Put small text in an orange square. The words go beside it, in `ink`.
- Use a cross for bad news. A cross means Close.

## HazardTape

Orange and black stripes. Something failed, or pressing this takes something away.

`accent` and `tape-dark`, 4px each, at 45°. It’s what keeps “Failed” from being taken for “Recording”: both need orange, but only one is striped.

It comes in three sizes and always runs along an edge. **Don’t** fill an area with it, or put words on it.

## Window

A box on the page that holds one subject. Its title sits between stripes, like the title bar of an old desktop.

- An `ink` edge on `panel`, a title in `caps-wide`, `space-5` inside.
- The square at the left of the title is `ink`. In a window that’s recording it’s `accent` and blinks.
- At the right of the title there’s room for one short fact, in `text-xs`. It stays on one line too.
- While it records, the state and the clock are `text-readout`, with one line under them in `text-sm`. That line never wraps: a long track title is cut short with “…”, and the time left is always shown whole.

**Don’t** put a window inside a window. Use rows, with a `line` between them.

## Modal

A window over the page, for a question or a report. The page behind it goes dark.

It has a close button where a window on the page has its square. Esc and a click outside close it too. The buttons are at the right: Cancel, then the one that does it.

**Ask as little as possible.** Things go to the Trash or can be undone, so they don’t need a question. Only two do: deleting a whole rip, and writing over files that are already there. Say what goes and what stays, in that order.

## RipBar

The slim bar across the top of every page of a rip. It says which rip you’re in and how far along it is.

`size-record` tall. A tick on each step that’s done, and an `accent` square beside the one you’re on. It’s in the same place from the recording to the finished files.

Keep all the step names while they fit beside the rip’s name and details. When space runs out, completed steps keep their ticks and leave their names to screen readers. Shorten the rip’s name only if it still won’t fit.

## Sidebar

The list at the left of every page: where you can go, then your latest rips.

- The page you’re on is solid `ink`. The rip that’s open is `chosen`, because solid `ink` on a rip already means it’s your turn.
- A recent rip has a 48px cover, centred beside the album and artist on separate lines. Leave `space-2` between the cover and the words, and `space-1` above the status if there is one.
- A finished rip has no label.
- A rip with no release info yet goes by its time: “Today, 6:40 PM”.

## Rows

A list of like things: tracks, files, search results. Rows are `size-control` tall with a `line` between them.

- Under the pointer a row gets `hover`. The one that’s open turns over to `ink`, and what’s in it uses the on-ink colours.
- Figures line up at the right, in figures of equal width.
- A problem is written on the row that has it.
- When the whole row can be pressed, show it: a button in the row turns over with it, such as Select in the search results.

## Lines

What a line looks like says what it means, so don’t swap them for variety.

Dashed is the one to be careful with. It means “not yet”: a place to drop a file, a track still waiting, a button that’s off, a start or end the app found by itself. It’s never just a lighter divider.

## Links

A solid underline goes somewhere. A dotted one explains itself in a help balloon.

- **Folder paths** are written with ›, from Music down. When there isn’t room, the front gives way and the end stays, because the end is the part that differs from rip to rip.
- The underline is `faint` until you point at it. The words stay the colour of the text around them, never orange.

## Field

Somewhere to type. While you’re in it, its edge is a 2px `accent` line, because a caret alone is easy to lose.

- The words in an empty field say what to type, in `mute`. They’re an example or a hint, never the field’s only name.
- A number has its unit in a cell at the right.
- What’s typed is kept when you leave the field or press Return.

## Stepper

A small whole number: how many tracks. − and + take it one down or up, and it can be typed.

It can be left empty where the app can work the number out: the field has a dash, − from the least empties it, and the words beside it say what happens then. A change that starts something says what it’ll do first, in a row under it, with the button that does it and Cancel.

## Select

One choice from a list, folded away until you want it.

The menu is `panel` with an `ink` edge and the `menu` shadow. The row under the pointer turns over, and a tick marks the one that’s on. If a name doesn’t say enough, one line under it in `text-xs` says what it does.

## Menu

Commands about one thing, from a More button or a right-click.

It looks as Select’s does. Each command names what it’s about (“Split B2 at 24:35”) and has a small icon before its words. A command that would do nothing isn’t there.

A menu can also say which of several something is, as the one in a track’s Title does: a tick instead of an icon, on the one it is now, and a line over the one that means none of them.

## Segmented

A few choices side by side, one of them on. Use it when there are two to five and it helps to see them all.

The one that’s on is solid `ink`. The others get `hover` under the pointer. More than five, or names that are long: use a Select.

## Switch

On or off, straight away. No Save button.

- **Switch** for a setting. The words beside it say what happens when it’s on.
- **Checkbox** for choosing which rows of a list to include, such as which tracks to make.
- **Some on** is only for a switch that stands for several others.

When a control can’t be used, its edge is dashed. Write the reason beside it, especially if it’s good news: “Wow: none to fix, both sides run true.”

## Progress

How much of a job is done. `accent` cells fill from the left while it’s working, and go to `faint` if it stops.

Under the bar, say which one it’s on and roughly how long is left. For one row in a list, use the thin line. When there’s no telling how long it’ll take, use the spinner instead: `⠹` in `accent-ink`, turning in hard steps.

## LevelMeter

How loud the record is coming in, left and right, from -60 to 0 dB.

- The bars are `ink`. Where the peaks should land, -16 to -6 dB, is `accent-soft` between two dashed `accent` lines.
- The square at the end of each bar is the clip light. It’s the only thing in the app that turns `clip` red.
- Say what to do in words beside it, with a number: “Turn the gain up about 15 dB.”

## Waveform

The recording, drawn in `ink`: a solid body, and hairlines for its peaks. Whatever isn’t in a track is hatched over in `faint`.

- **A start or an end** is a dashed `ink` line with a flag: “A1 ends”. Its flag points into its own track.
- **Where a track runs straight into the next** there’s one line with both flags, “A1 ends” to its left and “A2 starts” to its right, and no hatching.
- **The one you’ve selected** has a 2px `accent` line and its flag turns over to `ink`, with `paper` words.
- **A split set while recording** is a flag, “SPLIT”: on the recording page along the bottom, with a line where it was set; in the review, under the flag of the start it led to.
- **Where the next recording begins**, in a rip of several, is a solid 1px `ink` line, with a flag along the bottom: “NEXT RECORDING”. Over the tracks’ names, a strip says which recording is which: “RECORDING 1”, then its file’s name in `mute`.
- **The playhead** is a 1px `accent` line.

**Don’t** colour the wave itself. It’s the record, and it’s black.

## Icons

One small set, drawn on a 16-unit grid with a 1.25 line, square ends and no rounding. Play and Pause are the only filled ones.

They take the colour of the text beside them. Draw a new one on the same grid, at the same weight, and only if a word won’t do.

# The values

## Colours

| Name | Light | Dark | For |
|---|---|---|---|
| `paper` | `#f2f2f0` | `#0b0b0b` | The page, under its dots. Also the words on ink. |
| `panel` | `#fafaf9` | `#121212` | Every box on the page: windows, bars, controls. |
| `ink` | `#111111` | `#ececea` | Text on paper and panel, the edge of every window and control, and the fill of anything pressed, chosen or waiting for you. |
| `mute` | `#6b6b6b` | `#8e8e8c` | Second-rank text on paper and panel: hints, details, small labels. The quietest thing that is still read. |
| `faint` | `#8a8a87` | `#6a6a68` | Drawn, never read: brackets, slashes, dashed edges, hatching. 3:1 on paper and panel, so not for text. |
| `line` | `#cfcfcc` | `#323231` | The hairline between two rows. Decoration only. |
| `accent` | `#ff4f00` | `#ff5a1a` | The signal: live, now, or look here. A mark or a fill on paper, panel or ink, never a sentence. |
| `on-accent` | `#ffffff` | `#ffffff` | What sits on accent: a sign, or the word Record. Never black. 3.3:1 in light and 3.1:1 in dark, so signs and large bold words only. Small text stays off orange. |
| `accent-ink` | `#c43600` | `#ff7b47` | The signal as a figure or a small icon in a line of text, on paper and panel: “+53 s”, the warning triangle. |
| `accent-soft` | `rgb(255 79 0 / 0.1)` | `rgb(255 90 26 / 0.18)` | A stretch of a scale: where levels should land, what part of the recording is in view. |
| `tape-dark` | `#111111` | `#0b0b0b` | The dark stripe of hazard tape. The other stripe is accent, each 4px wide at 45°. |
| `clip` | `#e0001b` | `#ff2b40` | A meter’s clip light, and nothing else. The one red. |
| `hover` | `rgb(17 17 17 / 0.06)` | `rgb(236 236 234 / 0.07)` | A row, a tab or a menu’s edge under the pointer. |
| `chosen` | `rgb(17 17 17 / 0.1)` | `rgb(236 236 234 / 0.13)` | The row that is open now, in a list where solid ink means something else. |
| `dot` | `rgb(0 0 0 / 0.14)` | `rgb(255 255 255 / 0.09)` | The dots on the paper, 1.5px wide and 16px apart. |
| `mute-on-ink` | `#8e8e8c` | `#636361` | What mute becomes on ink. |
| `faint-on-ink` | `#6a6a68` | `#868683` | What faint becomes on ink. |
| `accent-on-ink` | `#ff7b47` | `#c43600` | What accent-ink becomes on ink. |

## Type

JetBrains Mono.

| Name | Size / line | Weight | Between letters | For |
|---|---|---|---|---|
| `text-readout` | 32px / 40px | 700 | -0.03em | What is happening while it records, and the clock. Read from the turntable. |
| `text-2xl` | 24px / 32px | 700 | 0 | The name of a rip, where a page is about one. |
| `text-lg` | 16px / 24px | 700 | 0 | The one line on a page that matters most: a page’s title, a clear answer, the word Record. |
| `text-sm` | 13px / 20px | 400 | 0 | Everything else: buttons, rows, sentences. |
| `text-sm-bold` | 13px / 20px | 700 | 0 | The name of what a row or a notice is about. |
| `text-xs` | 11px / 16px | 400 | 0 | Hints and details. In mute, or in ink where it has to be read. |
| `caps` | 11px / 16px | 500 | 0.12em | A label in capitals: a status, a setting’s name, a column’s heading. |
| `caps-wide` | 11px / 16px | 500 | 0.3em | The title of a window, between its stripes. |
| `text-scale` | 10px / 12px | 400 | 0 | Figures on a meter’s scale or under a waveform. Nowhere else. |

## Space

| Name | Value | For |
|---|---|---|
| `space-1` | 4px | The step everything is a multiple of. Between an icon and a figure beside it. |
| `space-2` | 8px | Between an icon and its word, and inside labels and small buttons. |
| `space-3` | 12px | Inside a button, a notice or a sidebar row. Between buttons. |
| `space-4` | 16px | Between the things in a bar, and from one row of controls to the next. Over and under what’s in a window, and between the windows on Review, where there’s most to fit. Also the pitch of the dots. |
| `space-5` | 20px | At a window’s sides, between one window and the next, and at the ends of a bar. Around Review. |
| `space-6` | 24px | Around a page’s content. Over and under the rows of a window in Settings. |

## Sizes

| Name | Value | For |
|---|---|---|
| `size-small` | 24px | A small button, a label, a square that only holds an icon. |
| `size-control` | 32px | A button, a field, a menu, a row in a table or the sidebar. |
| `size-record` | 40px | Record, and the bar that says which rip you are in. |
| `size-foot` | 52px | The bar at the foot of a page. |

## Corners

| Name | Value | For |
|---|---|---|
| `radius-none` | 0px | Everything. There are no rounded corners. |
| `radius-lamp` | 50% | A recording light, and the dot beside Record. The only round things. |

## Shadow

| Name | Value | For |
|---|---|---|
| `menu` | 2px 2px 0 #111111 in light, 2px 2px 0 #ececea in dark | Under a menu or a help balloon. Hard-edged, never blurred, and the only shadow there is. |

# What's settled

| Decided | So |
|---|---|
| Keep the stark black, white and orange | Two inks and one signal. Orange was used for more things before, and now has one job |
| One look for destructive actions, standard buttons and so on | Six kinds of button, picked by what they do. See Button |
| Black text on an orange button is hard to read | `on-accent` is white. Record is solid orange with white words |
| Black icons on orange are hard to see, too | Every sign on orange is white. See Sign |
| “Failed” shouldn’t look like “Recording” | Failed is striped, recording is a square with a dot. See Chip |
| Things that throw something away look the same everywhere | A trash can and hazard tape, at the left. See Button and ButtonBar |
| Orange points, black explains | Words in a notice are always `ink`. See Callout |
| A button turns over when you point at it | Black goes white and white goes black. Nothing goes orange |
| Waiting isn’t a warning | A waiting notice is a plain box with no orange. See Callout |
| The button says “Delete” | Delete, not “Move to Trash”. See Modal |
| Stripes for both “failed” and “this goes away” are fine | HazardTape keeps both meanings |
| A big white cross on orange is too much | Every sign is 36px, and bad news gets the warning triangle. See Sign |
| White on orange is fine for Record | It stays in the bright orange, at 3.3:1 in light and 3.1:1 in dark. A word this size usually wants 4.5:1, so `on-accent` is marked “hard to read”. Leave it: a deeper orange looks rusty |
| The keyboard’s orange outline stays as it is | It’s 2.9:1 on bare paper in light, just under 3:1. On a window or a bar, where most controls are, it’s 3.2:1 |
| The recording clock is as it is in the new pictures | 32px, the same size as what’s happening. It was 72px |
