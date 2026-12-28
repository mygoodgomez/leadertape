import argparse
import contextlib
import sys
from pathlib import Path

from . import LeadertapeError, folders, inputs, paths
from .catalogs import links
from .rip import output
from .rip.plan import Options
from .sound.sound_types import DEHISS_DB, DEHISS_DEFAULT, LEVELS, PRESETS, CleanSpec, LoudSpec


FIXES = ("wow", "speed")      # what --fix corrects


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="leadertape",
        description="Rip vinyl into tagged tracks. Splits a recording into files (320 kbps MP3s unless asked for others), using its "
                    "tracklist: a text file, or a "
                    f"{links.sources()} link for the release. With no files given, it uses the newest "
                    "recording and the newest .txt tracklist in the Recordings folder.",
    )
    ap.add_argument("files", nargs="*", help="the recording (.aif, .wav, .flac or .mp3), and the tracklist as a .txt file "
                                             "or a release link, in any order")
    ap.add_argument("--start", default="0", help="ignore everything before this time: 0:09:322 (min:sec:ms), 0:09.322 or 9.322")
    ap.add_argument("--folder", type=Path, help="where to look for the newest files (default: the Recordings folder: the web "
                                                "app's, or recordings/ in the repo)")
    ap.add_argument("--out", type=Path, help="where the rip's folder ('Artist - Album', or --folder-name) is created "
                                             "(default: the web app's folder for processed files, or output/ in the repo)")
    ap.add_argument("--tracklist", metavar="FILE", help="the tracklist as a text file, or - to read it from standard input "
                         "(pbpaste | leadertape --tracklist -): 'Artist:' and 'Album:' lines and one track per line, a release "
                         "link, or a tracklist copied from a Discogs page (see the README)")
    ap.add_argument("--dry-run", action="store_true", help="find the tracks and print the plan, without encoding")
    ap.add_argument("--refresh", action="store_true", help="ignore cached results (the analysis)")
    ap.add_argument("--no-notify", action="store_true", help="no macOS notification when done")
    out = ap.add_argument_group("what's made (320 kbps MP3s at -1 dBFS unless asked for others)")
    out.add_argument("--format", metavar="LIST", default="mp3",
                     help="one or more of " + ", ".join(output.FORMATS) + ", comma-separated (aiff,mp3); with more "
                          "than one, each goes in its own folder")
    out.add_argument("--mp3", choices=list(output.MP3_QUALITIES), default="320", help="the MP3s' quality: 320 kbps "
                                                                                   "(the default), 256, 192, or V0")
    out.add_argument("--bits", type=int, choices=output.BITS, default=24,
                     help="the lossless files' bit depth: 24 (the default) or 16, dithered")
    out.add_argument("--rate", choices=list(output.RATES), default="source",
                     help="the lossless files' sample rate: the recording's (source, the default), 44100, 48000, or "
                          "max48: 88.2 and 176.4 kHz go to 44.1 kHz, 96 and 192 kHz to 48 kHz, for players like CDJs")
    out.add_argument("--cdj", action="store_true", help="for DJ players: the same as --format aiff --bits 24 --rate max48")
    out.add_argument("--level", choices=list(output.LEVELS), default="peak",
                     help="peak: every track peaks at -1 dBFS (the default); as-recorded: no gain (see also --loud)")
    out.add_argument("--name", metavar="TEMPLATE", default=output.DEFAULT_NAME,
                     help=f"the files' names (default {output.DEFAULT_NAME!r}), from the fields "
                          + " ".join(f"{{{f}}}" for f in output.FIELDS) + "; an empty field drops out with the separator next to it")
    out.add_argument("--folder-name", metavar="TEMPLATE", default=output.DEFAULT_FOLDER,
                     help=f"the folder they go in, under --out (default {output.DEFAULT_FOLDER!r}); / makes subfolders, "
                          "as in '{album_artist}/{album} [{catno}]'")
    out.add_argument("--archive", action="store_true",
                     help="also write a cue sheet, and the exact splits, beside the recording")
    out.add_argument("--one-file", action="store_true",
                     help="also make the whole rip as one file, named after the album, with a cue sheet of its tracks")
    cl = ap.add_argument_group("cleanup (off unless asked for)")
    cl.add_argument("--clean", nargs="?", const="standard", metavar="PRESET",
                    help="light (derumble + gentle declick), standard (the default: derumble + declick) or "
                         f"heavy (standard + decrackle + {DEHISS_DEFAULT:g} dB dehiss)")
    cl.add_argument("--derumble", action="store_true", help="removes rumble below 20 Hz, without shifting the bass")
    cl.add_argument("--declick", nargs="?", const="normal", metavar="LEVEL", help="gentle, normal (default) or strong")
    cl.add_argument("--decrackle", nargs="?", const="normal", metavar="LEVEL",
                    help="repairs crackle: gentle, normal (default) or strong")
    lo, hi = DEHISS_DB
    cl.add_argument("--dehiss", nargs="?", const=f"{DEHISS_DEFAULT:g}", metavar="DB",
                    help=f"surface-noise reduction, {lo:g}–{hi:g} dB (default {DEHISS_DEFAULT:g})")
    cl.add_argument("--mono-bass", nargs="?", const="100", metavar="HZ",
                    help="make the bass mono below HZ (default 100); never part of a preset")
    cl.add_argument("--clean-tracks", metavar="LIST", help="clean only these tracks, by position in the recording: 1,3-5")
    cl.add_argument("--keep-removed", action="store_true",
                    help="save what the cleanup took out of each track, in a removed/ folder, to listen to")
    cl.add_argument("--fix", action="append", choices=FIXES, default=[], metavar="WHAT",
                    help="wow: correct the once-a-turn wow of an off-centre record, on the sides where it's deep "
                         "enough to correct; speed: correct the turntable's speed, as measured from the locked groove, "
                         "when it's 0.1%% off or more (--dry-run says what each side measures)")
    cl.add_argument("--speed", type=speed_ratio, metavar="RATIO",
                    help="correct the turntable's speed by this ratio for every track, for a recording with no locked "
                         "groove: 1.0042 is 0.42%% fast, which slows the files by that much")
    cl.add_argument("--loud", nargs="?", const="-9.5", metavar="LUFS",
                    help="raise each track towards LUFS (default -9.5) with a true-peak limiter at -1 dBTP")
    cl.add_argument("--max-limiting", type=float, default=4.0, metavar="DB",
                    help="with --loud, at most this much limiting (default 4 dB)")
    return ap


def speed_ratio(text: str) -> float:
    """--speed's ratio: within ±10% of 1, as no turntable set to the right speed is further off."""
    try:
        r = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text} isn't a number: give a ratio, as 1.0042 for 0.42% fast") from None
    if not 0.9 <= r <= 1.1:
        raise argparse.ArgumentTypeError(f"{text} is more than 10% off: give a ratio, as 1.0042 for 0.42% fast")
    return r


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["serve"]:
        return serve(argv[1:])
    args = build_parser().parse_args(argv)

    try:
        recordings, made = folders.recordings(args.folder), folders.files(args.out)
        clean_spec, loud_spec = cleanup_options(args)
        out_spec = output_options(args, loud_spec)
        audio_file, text_file, text = None, None, None
        for f in args.files:
            if f.startswith(("http://", "https://")) or links.kind(f):
                text = f if text is None else f"{text}\n{f}"
            elif Path(f).suffix.lower() in inputs.AUDIO_EXTS and audio_file is None:
                audio_file = Path(f)
            elif Path(f).suffix.lower() in inputs.TEXT_EXTS and text_file is None:
                text_file = Path(f)
            elif Path(f).suffix.lower() in inputs.IMAGE_EXTS:
                raise LeadertapeError(f"{f}: screenshots aren't read any more. Give the tracklist as text, "
                                    f"or a link to the release on {links.sources()}.")
            else:
                raise LeadertapeError(f"Don't know what to do with {f}.")
        if args.tracklist == "-":
            text = sys.stdin.read() + (f"\n{text}" if text else "")
        elif args.tracklist:
            text_file = Path(args.tracklist)
        if audio_file is None:
            audio_file = inputs.newest(recordings.there(), inputs.AUDIO_EXTS)
            if audio_file is None:
                raise LeadertapeError(f"No recording (.aif, .wav, .flac or .mp3) in {recordings.path}. Put it there, or give its path.")
        if text_file is None and text is None:
            text_file = inputs.newest(recordings.there(), inputs.TEXT_EXTS)
            if text_file is None:
                raise LeadertapeError(f"No tracklist (.txt) in {recordings.path}. Put one there, or give a .txt file or a "
                                    f"{links.sources()} link.")
            if not args.files:
                gap_h = abs(text_file.stat().st_mtime - audio_file.stat().st_mtime) / 3600
                if gap_h > 12:
                    print(f"Note: the newest tracklist ({text_file.name}) is {gap_h:.0f} h apart from the recording "
                          f"({audio_file.name}). Using them anyway.", flush=True)
        for f in (audio_file, text_file):
            if f is not None and not f.is_file():
                raise LeadertapeError(f"{f} doesn't exist.")
        if text_file is not None and text is not None:
            text = text_file.read_text() + "\n" + text      # a file and a link: the link is the file's release's
            text_file = None
        opts = Options(
            audio=audio_file.expanduser().resolve(), tracklist_file=text_file.expanduser().resolve() if text_file else None,
            tracklist_text=text, start=inputs.parse_time(args.start), out_root=made.path if args.dry_run else made.ready(),
            dry_run=args.dry_run, notify=not args.no_notify,
            refresh=args.refresh, clean=clean_spec, loud=loud_spec, keep_removed=args.keep_removed,
            output=out_spec, fix_wow="wow" in args.fix, fix_speed="speed" in args.fix, speed=args.speed,
        )
        from .rip.sound_code import pipeline     # (`leadertape serve` starts without it)
        pipeline.run(opts)
    except LeadertapeError as e:
        print(f"leadertape: {e}", file=sys.stderr)
        if not args.no_notify and not args.dry_run:
            with contextlib.suppress(OSError):
                inputs.notify(f"Failed: {e}"[:200])
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def serve(argv: list[str]) -> int:
    """`leadertape serve`: the web app, at http://127.0.0.1:PORT, on this Mac only."""
    ap = argparse.ArgumentParser(prog="leadertape serve", description="Run Leadertape, which rips vinyl into tagged tracks, on this Mac.")
    ap.add_argument("--port", type=int, default=8765, help="port to listen on (default 8765)")
    ap.add_argument("--folder", type=Path, help="where recordings go, for this run (default: the folder set in Settings, "
                                                "or recordings/ in the repo)")
    ap.add_argument("--out", type=Path, help="where the folders of made files go, for this run (default: the folder set in "
                                             "Settings, or output/ in the repo)")
    ap.add_argument("--open", action="store_true", help="open the page in the browser (it's left to you otherwise, "
                    "so a tab already open isn't joined by another each time Leadertape starts)")
    ap.add_argument("--no-open", action="store_true", help=argparse.SUPPRESS)   # the old default's way out
    ap.add_argument("--no-notify", action="store_true", help="no macOS notifications, whatever Settings says")
    # For development: record FILE, played in real time, instead of an audio interface, to try recording
    # without a turntable. `none`: there's no interface at all.
    ap.add_argument("--fake-input", metavar="FILE", help=argparse.SUPPRESS)
    # Started by the Mac app's shell, which reads stdout and holds stdin open: see server/shell.py.
    ap.add_argument("--app", action="store_true", help=argparse.SUPPRESS)
    # For development: the page as the Mac app shows it, with a pretend app in place of the real one
    # (docs/mac-app.md, “The bridge”), so what only the app shows can be seen and tested in a browser.
    ap.add_argument("--fake-host", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    shell = token = None
    if args.app:
        from .server import shell as app_shell
        if not (token := app_shell.token()):
            ap.error(f"--app needs the shell's token in {app_shell.TOKEN_VAR}, at least "
                     f"{app_shell.SHORTEST_TOKEN} characters long.")
        shell = app_shell.Shell()           # stdout is the shell's from here on
    fake = None
    if args.fake_input == "none":
        fake = {"file": None}
    elif args.fake_input:
        from .sound.audio import probe
        file = Path(args.fake_input).expanduser().resolve()
        try:
            probe(file)
        except (KeyError, ValueError):
            ap.error(f"--fake-input: {file} isn't a recording that can be read")
        fake = {"file": str(file), "speed": 1, "name": f"Pretend interface ({file.name})"}
    import threading
    import webbrowser

    from .server.app import LoadsSoundLater, create_app

    home = paths.home()

    import uvicorn

    from .server import webbuild
    if problem := webbuild.build():           # in a checkout, after pulling changes to web/
        print(problem, file=sys.stderr)
    app = create_app(args.folder, args.out, home=home, notify=not args.no_notify, token=token,
                     fake_input=fake, show_notification=shell and shell.notify,
                     fake_host=args.fake_host, app_shell=args.app, show_in_finder=shell and shell.reveal)
    def listening(port: int) -> None:
        """Said once the server is listening, so the page can be opened straight away, on the port it's really on
        (with --port 0, the free one it was given). The shell is told by the ready line instead."""
        url = f"http://127.0.0.1:{port}/"
        print(f"Leadertape is running at {url}  (Ctrl-C to stop)", flush=True)
        if args.open:
            threading.Thread(target=webbrowser.open, args=[url], daemon=True).start()

    def shell_listening(port: int) -> None:
        """The same for the shell; then it's told what's running, as it changes: the app keeps the Mac awake for it. (Only
        then: a recording left from last time can be being saved already.)"""
        shell.ready(port)
        shell.follow(app.state.activity)
    # Ctrl-C: the app's event streams are told to end, so a page left open doesn't keep the server running
    # (it waits for every request to finish); anything else still going is cut off after a few seconds.
    from .server.shell import KEEP_ALIVE_S, server_class as listening_server
    server_class = listening_server(shell_listening if shell else listening)
    server = server_class(uvicorn.Config(LoadsSoundLater(app), host="127.0.0.1", port=args.port, log_level="warning",
                                         timeout_graceful_shutdown=5, timeout_keep_alive=KEEP_ALIVE_S))
    handle_exit = server.handle_exit

    def on_exit(sig, frame) -> None:
        app.state.stopping.set()
        handle_exit(sig, frame)
    server.handle_exit = on_exit
    if shell:
        def on_stdin_closed() -> None:         # as Ctrl-C, without a signal to pass on once stopped
            app.state.stopping.set()
            server.should_exit = True
        shell.on_stdin_closed(on_stdin_closed)
    try:
        server.run()
    except KeyboardInterrupt:                  # uvicorn passes Ctrl-C on once it has stopped cleanly
        return 130
    return 0


def cleanup_options(args) -> tuple[CleanSpec | None, LoudSpec | None]:
    """Turn the cleanup options into specs. An option with an optional value can swallow a file name
    that follows it (`--declick rec.aif`): that's given back to the file list."""
    def value(name: str, default: str):
        v = getattr(args, name)
        if v is not None and (Path(v).suffix.lower() in inputs.AUDIO_EXTS | inputs.TEXT_EXTS or links.kind(v)):
            args.files.append(v)
            return default
        return v

    def level(name: str):
        v = value(name, "normal")
        if v is not None and v not in LEVELS:
            raise LeadertapeError(f"--{name.replace('_', '-')} takes {', '.join(LEVELS)}, not {v!r}.")
        return v

    def number(name: str, default: str):
        v = value(name, default)
        try:
            return None if v is None else float(v)
        except ValueError:
            raise LeadertapeError(f"--{name.replace('_', '-')} takes a number, not {v!r}.") from None

    spec = CleanSpec()
    preset = value("clean", "standard")
    if preset is not None:
        if preset not in PRESETS:
            raise LeadertapeError(f"--clean takes {', '.join(PRESETS)}, not {preset!r}.")
        for k, v in PRESETS[preset].items():
            setattr(spec, k, v)
    spec.derumble = spec.derumble or args.derumble
    for name in ("declick", "decrackle"):
        v = level(name)
        if v is not None:
            setattr(spec, name, v)
    dehiss = number("dehiss", f"{DEHISS_DEFAULT:g}")
    if dehiss is not None:
        lo, hi = DEHISS_DB
        if not lo <= dehiss <= hi:
            raise LeadertapeError(f"--dehiss takes {lo:g} to {hi:g} dB; more than {DEHISS_DEFAULT:g} can dull hats "
                                  "and cymbals, and make a fade sound underwater.")
        spec.dehiss = dehiss
    mono = number("mono_bass", "100")
    if mono is not None:
        if not 40 <= mono <= 300:
            raise LeadertapeError("--mono-bass takes 40 to 300 Hz.")
        spec.mono_bass = mono
    if args.clean_tracks:
        spec.tracks = parse_positions(args.clean_tracks)
    if args.clean_tracks and not spec.any:
        raise LeadertapeError("--clean-tracks needs --clean or a cleanup step.")
    if args.keep_removed and not spec.any:
        raise LeadertapeError("--keep-removed needs --clean or a cleanup step.")

    target = number("loud", "-9.5")
    loud = None
    if target is not None:
        if not -20 <= target <= -5:
            raise LeadertapeError("--loud takes a target from -20 to -5 LUFS.")
        if not 0 <= args.max_limiting <= 12:
            raise LeadertapeError("--max-limiting takes 0 to 12 dB.")
        loud = LoudSpec(target_lufs=target, max_gr_db=args.max_limiting)
    return (spec if spec.any else None), loud


def output_options(args, loud: LoudSpec | None) -> output.OutputSpec:
    formats = [f.strip().lower() for f in args.format.split(",") if f.strip()]
    spec = output.OutputSpec(formats=formats, mp3=args.mp3, bits=args.bits, rate=args.rate, level=args.level,
                             name=args.name, folder=args.folder_name, archive=args.archive, one_file=args.one_file)
    if args.cdj:
        if args.format != "mp3" or args.bits != 24 or args.rate != "source":
            raise LeadertapeError("--cdj sets the format, bits and rate: leave out --format, --bits and --rate.")
        spec.formats, spec.bits, spec.rate = ["aiff"], 24, "max48"
    if loud and args.level != "peak":
        raise LeadertapeError("--loud sets the level: leave out --level.")
    return spec.check()


def parse_positions(text: str) -> set[int]:
    out: set[int] = set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        try:
            if "-" in part:
                a, b = (int(x) for x in part.split("-", 1))
                out.update(range(min(a, b), max(a, b) + 1))
            else:
                out.add(int(part))
        except ValueError:
            raise LeadertapeError(f"--clean-tracks takes positions like 1,3-5, not {text!r}.") from None
    return out
