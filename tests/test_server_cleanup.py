"""The web app's API for the review's Cleanup box, and the cleanup a rip starts with."""

import time

import numpy as np
import pytest

from leadertape import paths

from api_client import TRACKLIST, start, wait, with_faults


def test_cleanup_edits(client, monkeypatch, tmp_path):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    assert client.get(f"/api/jobs/{job_id}/clicks", params={"start": 10, "end": 20}).json() == {"times": []}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"derumble": True, "declick": "normal", "dehiss": 6},
                                                       "loud": {"target_lufs": -10}})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["settings"]["clean"]["declick"] == "normal" and plan["settings"]["loud"]["target_lufs"] == -10
    assert plan["cleanup"][0] == "Click repair (normal)" and any("Hiss" in c for c in plan["cleanup"])
    assert "times" in client.get(f"/api/jobs/{job_id}/clicks", params={"start": 10, "end": 20}).json()
    for v in ("cleaned", "removed"):
        wav = client.get(f"/api/jobs/{job_id}/audio", params={"start": 30, "end": 36, "variant": v})
        assert wav.status_code == 200 and wav.content[:4] == b"RIFF"
    # Switching quickly between Original, Cleaned and Removed asks for slices side by side, the same one
    # again while it's still being made: each is made once, and every answer is whole.
    from concurrent.futures import ThreadPoolExecutor
    from leadertape.rip import preview
    made, real = [], preview.preview
    monkeypatch.setattr(preview, "preview", lambda plan, a, b, v, dest, **kw: (made.append(v), time.sleep(0.3), real(plan, a, b, v, dest, **kw))[2])
    asks = ["cleaned", "original", "cleaned", "removed", "cleaned", "original", "removed"]
    get = lambda v: client.get(f"/api/jobs/{job_id}/audio", params={"start": 40, "end": 46, "variant": v})
    with ThreadPoolExecutor(len(asks)) as pool:
        answers = list(pool.map(get, asks))
    assert all(r.status_code == 200 for r in answers), [r.text for r in answers if r.status_code != 200]
    assert sorted(made) == ["cleaned", "original", "removed"]
    for v in set(asks):
        assert len({r.content for r, a in zip(answers, asks) if a == v}) == 1
    assert not [p for p in (paths.previews() / job_id).iterdir() if p.name.startswith(".")]
    # Only the loudness changes; the cleanup stays.
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"loud": None}).json()
    assert plan["settings"]["loud"] is None and plan["settings"]["clean"]["dehiss"] == 6
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"dehiss": 30}}).status_code == 400
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"dehiss": 12}})     # 10 dB at most
    assert r.status_code == 400 and r.json()["detail"] == "Hiss reduction takes 3 to 10 dB."
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": None}).json()
    assert plan["settings"]["clean"] is None and plan["cleanup"] == []
    spots = client.get(f"/api/jobs/{job_id}/spots").json()
    assert [s["label"] for s in spots] == ["The intro", "The quietest passage", "The loudest part"]
    assert all(s["end"] - s["start"] == 20 for s in spots)


def test_a_fault_of_the_setup_is_fixed_and_not(client):
    """A check on a channel or a hum that was measured has the fix it can have, off until it's asked for. On, the check's
    gone and there's something to hear on Cleaned and Removed with no cleanup; off, it's back. One that wasn't found
    can't be fixed."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    url = f"/api/jobs/{job_id}/plan"
    plan = client.get(url).json()
    assert plan["settings"]["fixes"] == [] and all(c["fix"] is None for c in plan["checks"])
    r = client.patch(url, json={"fix": {"polarity": True}})
    assert r.status_code == 400 and r.json()["detail"] == "That wasn't found in this recording, so there's nothing to fix."
    assert client.patch(url, json={"fix": {"speed": True}}).status_code == 422
    with_faults(client.app.state.jobs, job_id)
    plan = client.get(url).json()
    assert plan["settings"]["fixes"] == [{"kind": "balance", "name": "Left channel +1.8 dB", "on": False},
                                         {"kind": "polarity", "name": "Right channel flipped", "on": False}]
    assert [(c["id"], c["fix"]) for c in plan["checks"] if c["kind"] == "channels"] == [
        ("channels:balance", "balance"), ("channels:polarity", "polarity")]
    ask = lambda v: client.get(f"/api/jobs/{job_id}/audio", params={"start": 30, "end": 34, "variant": v})     # noqa: E731
    assert ask("removed").status_code == 400
    cleaned = ask("cleaned").content
    plan = client.patch(url, json={"fix": {"polarity": True}}).json()
    assert [f["on"] for f in plan["settings"]["fixes"]] == [False, True] and plan["cleanup"] == ["Right channel flipped"]
    assert [c["id"] for c in plan["checks"] if c["kind"] == "channels"] == ["channels:balance"]
    assert ask("removed").status_code == 200 and ask("cleaned").content != cleaned
    assert client.patch(url, json={"tags": {}}).json()["settings"]["fixes"] == plan["settings"]["fixes"]       # it stays
    plan = client.patch(url, json={"fix": {"polarity": False}}).json()
    assert [c["id"] for c in plan["checks"] if c["kind"] == "channels"] == ["channels:balance", "channels:polarity"]
    assert plan["cleanup"] == [] and ask("cleaned").content == cleaned


def deep_wow(client, job_id, cents=17.2):
    """Give a rip's recording a side whose once-a-turn wow is deep enough to correct, ±1% (the TEST recording's
    tones are steady), or as deep as `cents` says."""
    from leadertape.sound.wow import LAPS, WowReading
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    plan.wow = [WowReading("", "33⅓", LAPS["33⅓"], [0.01] + [0.0] * 11, (0.0, plan.info["duration"]), (0.01, 0.01),
                           cents, 20.0, True, True)]
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")


def test_the_wow_switch_is_only_for_a_side_that_needs_it(client):
    """Wow can't be turned on when no side wobbles enough (the server refuses it), and can when
    one does. It's the rip's own: not a default for the next."""
    from leadertape.rip.plan import NO_WOW, NO_WOW_READING
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    # (There's too little music on the TEST recording to tell from, which isn't the same as a record that runs true.)
    assert plan["settings"]["wow"] == {"on": False, "sides": [], "why": NO_WOW_READING, "said": "couldn't be measured", "fine": False}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    assert r.status_code == 400 and r.json()["detail"] == NO_WOW_READING
    deep_wow(client, job_id, cents=0.9)
    now = client.get(f"/api/jobs/{job_id}/plan").json()["settings"]["wow"]
    assert now == {"on": False, "sides": [], "why": NO_WOW, "said": "none to fix, it runs true", "fine": True}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    assert r.status_code == 400 and r.json()["detail"] == NO_WOW
    deep_wow(client, job_id)
    assert client.get(f"/api/jobs/{job_id}/plan").json()["settings"]["wow"] == {
        "on": False, "sides": [""], "why": None, "said": None, "fine": False}
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True}).json()
    assert plan["settings"]["wow"]["on"] and plan["cleanup"] == ["Off-centre wow corrected"]
    assert client.patch(f"/api/jobs/{job_id}/plan", json={"tags": {}}).json()["settings"]["wow"]["on"]   # it stays
    assert "wow" not in client.get("/api/settings").json()
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": False}).json()
    assert not plan["settings"]["wow"]["on"] and plan["cleanup"] == []


def test_the_wows_thing_to_check_goes_while_wow_is_on(client):
    """A side's wow is a thing to check until Wow is turned on, which deals with it; turned off, it's one again.
    What was measured stays in Notes either way."""
    from leadertape.sound import wow as W
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    deep_wow(client, job_id)
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    text = W.warning(plan.wow[0])
    plan.report.warn(text, "wow")
    plan.report.notes.append(W.note(plan.wow[0]))
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    checks = lambda p: [c["text"] for c in p["checks"]]          # noqa: E731
    assert text in checks(client.get(f"/api/jobs/{job_id}/plan").json())
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True}).json()
    assert text not in checks(plan) and W.note(jobs.plan(job_id).wow[0]) in plan["notes"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"wow": False}).json()
    assert text in checks(plan)


def test_cleaned_has_the_wow_corrected_and_removed_doesnt(client, monkeypatch):
    """With the switch on, Cleaned is the stretch as the files will have it, the wow corrected (here, a steady tone
    made to swing by the ±1% said to be there): it can be heard with no other cleanup, and a Cleaned stretch already
    made is made again when the switch changes. Removed is what the cleanup takes out, the same with the switch on
    or off."""
    from leadertape.rip import preview
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    deep_wow(client, job_id)
    made, real = [], preview.preview
    monkeypatch.setattr(preview, "preview", lambda plan, a, b, v, dest, **kw: (made.append(v), real(plan, a, b, v, dest, **kw))[1])
    hear = lambda v: client.get(f"/api/jobs/{job_id}/audio", params={"start": 10, "end": 16, "variant": v})
    client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    wow_only = hear("cleaned")
    assert wow_only.status_code == 200 and wow_only.content[:4] == b"RIFF"
    assert pitch_swing(wow_only.content) > 0.015 > 0.002 > pitch_swing(hear("original").content)
    client.patch(f"/api/jobs/{job_id}/plan", json={"cleanup": {"declick": "normal"}})
    on = {v: hear(v).content for v in ("cleaned", "removed")}
    client.patch(f"/api/jobs/{job_id}/plan", json={"wow": False})
    off = {v: hear(v).content for v in ("cleaned", "removed")}
    assert on["removed"] == off["removed"]
    assert pitch_swing(on["cleaned"]) > 0.015 > 0.002 > pitch_swing(off["cleaned"])
    client.patch(f"/api/jobs/{job_id}/plan", json={"wow": True})
    assert hear("cleaned").content == on["cleaned"]             # (kept from before)
    assert made.count("cleaned") == 3 and made.count("removed") == 1


def fast_turntable(client, job_id, speed=1.0042):
    """Give a rip's recording a reading from a locked groove: its turntable ran `speed` (0.42% fast)."""
    from leadertape.sound.speed import SpeedReading, TURNS
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    plan.speed_readings = [SpeedReading("", "33⅓", TURNS["33⅓"] / speed, speed, 12, 0.00001, (56.0, 58.0), "Second",
                                        (0.0, plan.info["duration"]))]
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")


def test_the_speeds_thing_to_check_goes_while_turntable_speed_is_on(client):
    """The turntable's speed is a thing to check until Turntable speed is turned on, which deals with it; turned
    off, it's one again. What was measured stays in Notes either way."""
    from leadertape.sound import speed as S
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    fast_turntable(client, job_id)
    jobs = client.app.state.jobs
    plan = jobs.plan(job_id)
    text, note = S.warning(plan.speed_readings[0]), S.note(plan.speed_readings[0])
    plan.report.warn(text, "speed")
    plan.report.notes.append(note)
    jobs.write_plan(plan, jobs.folder(job_id) / "plan.json")
    checks = lambda p: [c["text"] for c in p["checks"]]          # noqa: E731
    assert text in checks(client.get(f"/api/jobs/{job_id}/plan").json())
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": True}).json()
    assert text not in checks(plan) and note in plan["notes"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": False}).json()
    assert text in checks(plan)


def test_the_speed_switch_is_only_for_a_turntable_that_was_off(client, monkeypatch):
    """Turntable speed can't be turned on with no locked groove to measure, nor with a speed that was
    right (the server refuses it, and says why), and can with one 0.1% off or more, saying by how much. On, the
    tracks' lengths are as the files will be; Review's Cleaned still plays in the recording's time."""
    from leadertape.rip import preview
    from leadertape.rip.plan import NO_SPEED, NO_SPEED_READING
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["speed"] == {"on": False, "by": None, "why": NO_SPEED_READING, "said": "couldn't be measured", "fine": False}
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": True})
    assert r.status_code == 400 and r.json()["detail"] == NO_SPEED_READING
    fast_turntable(client, job_id, 1.0004)
    now = client.get(f"/api/jobs/{job_id}/plan").json()["settings"]["speed"]
    assert (now["why"], now["said"], now["fine"]) == (NO_SPEED, "right, within 0.04%", True)
    fast_turntable(client, job_id)
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert plan["settings"]["speed"] == {"on": False, "by": "+0.42%", "why": None, "said": None, "fine": False}
    lengths = [t["length"] for t in plan["tracks"]]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": True}).json()
    assert plan["settings"]["speed"]["on"] and plan["cleanup"] == ["The turntable's speed corrected (+0.42%)"]
    assert [t["length"] for t in plan["tracks"]] == [pytest.approx(n * 1.0042) for n in lengths]
    assert "speed" not in client.get("/api/settings").json()
    made, real = [], preview.preview
    monkeypatch.setattr(preview, "preview", lambda plan, a, b, v, dest, **kw: (made.append(preview.time_map(plan, a)),
                                                                              real(plan, a, b, v, dest, **kw))[1])
    hear = client.get(f"/api/jobs/{job_id}/audio", params={"start": 10, "end": 16, "variant": "cleaned"})
    assert hear.status_code == 200 and made == [None]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"speed": False}).json()
    assert not plan["settings"]["speed"]["on"] and plan["cleanup"] == []


def pitch_swing(wav: bytes) -> float:
    """How far the TEST recording's 220 Hz tone swings in pitch in a WAV, peak to peak, as a share: its frequency
    in each quarter second, to 1/16 Hz."""
    import io
    import wave
    with wave.open(io.BytesIO(wav)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())[:, 0] / 32768
    n = sr // 4
    found = [np.argmax(np.abs(np.fft.rfft(x[i:i + n] * np.hanning(n), 16 * sr))[:16 * 400]) / 16
             for i in range(0, len(x) - n, n)]
    return float(np.ptp(found)) / 220


def cleanup_of(client, job_id):
    """A rip's cleanup once its tracks are found: the settings, and the steps in words."""
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    return plan["settings"]["clean"], plan["cleanup"]


def test_a_rip_started_with_the_low_end_defaults_has_them_in_its_cleanup(client):
    s = client.put("/api/settings", json={"clean": "light", "mono_bass": 120}).json()
    assert s["derumble"] is None and s["mono_bass"] == 120
    job = client.get(f"/api/jobs/{start(client)}").json()
    assert job["settings"]["derumble"] is None and job["settings"]["mono_bass"] == 120
    spec, steps = cleanup_of(client, job["id"])
    assert spec["declick"] == "gentle" and spec["derumble"] and spec["mono_bass"] == 120    # light's, and mono bass
    assert sorted(steps) == ["Click repair (gentle)", "Mono bass (below 120 Hz)", "Rumble filter (below 20 Hz)"]


def test_with_no_preset_and_the_rumble_filter_on_only_the_rumble_filter_runs(client):
    client.put("/api/settings", json={"clean": "none", "derumble": True})
    spec, steps = cleanup_of(client, start(client))
    assert spec == {"derumble": True, "declick": None, "decrackle": None, "dehiss": None, "mono_bass": None,
                    "tracks": None}
    assert steps == ["Rumble filter (below 20 Hz)"]


def test_the_rumble_filter_switched_off_is_off_whatever_the_preset(client):
    client.put("/api/settings", json={"clean": "standard", "derumble": False})
    spec, steps = cleanup_of(client, start(client))
    assert not spec["derumble"] and spec["declick"] == "normal"          # the rest of the preset stays
    assert steps == ["Click repair (normal)"]


def test_a_mono_bass_default_out_of_range_is_refused(client):
    assert client.put("/api/settings", json={"mono_bass": 100}).status_code == 200
    for hz in (39, 301):
        r = client.put("/api/settings", json={"mono_bass": hz})
        assert r.status_code == 400 and r.json()["detail"] == "Mono bass takes 40 to 300 Hz.", r.text
    assert client.get("/api/settings").json()["mono_bass"] == 100        # nothing saved
    for hz in (40, 300):
        assert client.put("/api/settings", json={"mono_bass": hz}).status_code == 200
    # A rip's own is held to the same.
    r = client.post("/api/jobs", json={"recording": "TEST recording.aif", "tracklist_text": TRACKLIST, "mono_bass": 30})
    assert r.status_code == 400 and r.json()["detail"] == "Mono bass takes 40 to 300 Hz."


def test_a_rips_own_low_end_choices_beat_the_defaults(client):
    client.put("/api/settings", json={"clean": "none", "derumble": True, "mono_bass": 100})
    job_id = start(client, tracklist_text=TRACKLIST, derumble=False, mono_bass=None)     # both off, for this rip
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["settings"]["derumble"] is False and job["settings"]["mono_bass"] is None
    assert cleanup_of(client, job_id) == (None, [])
    job_id = start(client, tracklist_text=TRACKLIST, mono_bass=150)       # what isn't given is the defaults'
    spec, steps = cleanup_of(client, job_id)
    assert spec["derumble"] and spec["mono_bass"] == 150
    assert sorted(steps) == ["Mono bass (below 150 Hz)", "Rumble filter (below 20 Hz)"]
