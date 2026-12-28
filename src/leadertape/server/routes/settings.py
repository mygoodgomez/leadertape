"""Settings: the defaults for new rips, the two folders, the notifications and the files' names."""

import dataclasses
import os
from typing import Literal

from fastapi import FastAPI, HTTPException

from ... import LeadertapeError, folders, inputs, settings
from ...catalogs import discogs
from ...rip import output
from ...sound.sound_types import PRESETS, check_mono_bass
from .. import schemas
from ..shared import Shared


def add(app: FastAPI, shared: Shared) -> None:
    recordings_folder, files_folder = shared.recordings_folder, shared.files_folder
    recordings, files = recordings_folder.given, files_folder.given       # (`leadertape serve --folder` and `--out`)
    native, notify, notifier = shared.native, shared.notify, shared.notifier
    defaults_file, settings_lock = shared.defaults_file, shared.settings_lock
    saved, defaults = shared.saved, shared.defaults

    @app.get("/api/settings")
    def get_settings() -> schemas.AppSettings:
        d = defaults()
        return {**d.model_dump(), "making": d.output.spec().describe(), "notify_off_by_flag": not notify,
                "discogs_token_set": bool(discogs.token()), "discogs_from_env": bool(os.environ.get("DISCOGS_TOKEN")),
                "discogs_key": discogs.key_state(),
                "recordings_folder": str(recordings_folder.path), "files_folder": str(files_folder.path),
                "recordings_folder_by_flag": recordings is not None, "files_folder_by_flag": files is not None}

    @app.put("/api/settings")
    def put_settings(body: schemas.SettingsEdit) -> schemas.AppSettings:
        """Change the defaults for new rips, the input to record from and the two folders: what's given; the rest is
        kept. A folder is checked, and made if it isn't there; "" or null goes back to the default one. Nothing is
        moved: what's in the folder there was stays, and rips go on reading their recordings there."""
        given = body.model_dump(include=body.model_fields_set - {"discogs_token"})
        if given and saved()[1] == "newer":       # (said before a folder is made, and again below)
            raise LeadertapeError(settings.NEWER_UNCHANGED)
        # The folders are checked first, outside the lock: macOS may be asking about one meanwhile.
        for folder, name, flag in ((recordings_folder, "recordings_folder", "--folder"),
                                   (files_folder, "files_folder", "--out")):
            if name in given:
                if folder.given:
                    raise LeadertapeError(f"The {folder.what} is set by `leadertape serve {flag}`, for as long as it runs.")
                typed = (given[name] or "").strip()
                given[name] = str(folders.check(typed, folder.what, native)) if typed else None
        with settings_lock:                       # read, changed and written back: one at a time
            d, left = saved()
            if left == "newer" and given:
                raise LeadertapeError(settings.NEWER_UNCHANGED)
            now = d.model_dump()
            if "notify" in given:                # a switch not given stays as it is
                given["notify"] = {**now["notify"], **body.notify.model_dump(exclude_unset=True)}
            d = schemas.Defaults(**{**now, **given})
            if d.clean not in ("none", *PRESETS):
                raise LeadertapeError("Unknown cleanup preset.")
            check_mono_bass(d.mono_bass)
            if not -20 <= d.loud_target <= -5:
                raise LeadertapeError("The loudness target must be between -20 and -5 LUFS.")
            if not 0 <= d.loud_max_gr_db <= 12:
                raise LeadertapeError("The most limiting must be between 0 and 12 dB.")
            d.output = schemas.OutputEdit(**dataclasses.asdict(d.output.spec()))
            if given and left == "unreadable":    # new settings, the old file kept beside them
                settings.keep_aside(defaults_file)
            if given or not left:
                settings.write(defaults_file, d.model_dump())
        if "discogs_token" in body.model_fields_set:
            discogs.save_token(body.discogs_token)
        return get_settings()

    @app.get("/api/settings/folders")
    def folders_now() -> schemas.FoldersNow:
        """Whether each of the two folders can be used now, as Settings › Files & Output says it: asked as the pane
        opens and each time the page comes back to the front, so a folder allowed in System Settings meanwhile (or its
        disk plugged in) stops saying it can't. Trying it is what has macOS ask, in a folder it guards. Nothing is
        made. A folder a cloud service syncs is said too (`synced`), though it can be used."""
        def now(folder: folders.Folder) -> dict:
            e = folder.problem()
            return {"problem": e and str(e), "refused": isinstance(e, folders.NotAllowed), "synced": folder.synced()}
        return {"recordings_folder": now(recordings_folder), "files_folder": now(files_folder)}

    @app.post("/api/settings/folders/{name}/show")
    def show_folder(name: Literal["recordings_folder", "files_folder"]) -> schemas.Opened:
        """Show one of the two folders in the Finder. One that isn't there says why, if it can't be made (its disk
        unplugged); else it's made with the first recording or the first files."""
        folder = recordings_folder if name == "recordings_folder" else files_folder
        path = folder.path
        if not path.exists():
            raise folder.problem() or LeadertapeError(f"There's no folder {path.name} yet: it's made when it's first needed.")
        (shared.show_in_finder or inputs.reveal)(path)
        return {"opened": str(path)}

    @app.post("/api/notify/test")
    def test_notification() -> schemas.NotifySent:
        """Send a notification, whichever kinds are switched on (unless they all are off), to show that
        macOS lets them through."""
        if not notify:
            raise HTTPException(409, "Notifications are off: Leadertape was started with --no-notify.")
        if not defaults().notify.on:
            raise HTTPException(409, "Notifications are all switched off: switch one on first.")
        return {"sent": notifier.test()}

    @app.post("/api/names/example")
    def name_example(body: schemas.OutputEdit) -> schemas.NameExampleResult:
        """Where a made-up track's first file would go with these settings, for the page to show as the names
        are typed: as `Plan.plan_files` places it."""
        try:
            spec = body.spec()
        except LeadertapeError as e:
            return {"path": "", "problem": str(e)}
        values = output.EXAMPLE
        folder = files_folder.path.joinpath(*output.folders(spec.folder, values))
        return {"path": str(spec.path(folder, output.file_name(spec.name, values), spec.formats[0])), "problem": ""}
