"""The web app's API for covers: one chosen, and the files tagged with it."""

import subprocess

import mutagen
import pytest

from leadertape.rip import art

from api_client import approve_replacement, start, wait


def make_image(path, w, h):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=red:s={w}x{h}", "-frames:v", "1",
                    str(path)], check=True)
    return path.read_bytes()


def keep_cover(client, job_id, name, data):
    return client.post(f"/api/jobs/{job_id}/covers", files={"file": (name, data, "application/octet-stream")})


def apic(path):
    tag = mutagen.File(path).tags.getall("APIC")
    return (tag[0].data, tag[0].mime) if tag else None


def test_choosing_a_cover(client, tmp_path):
    """An image kept with the rip, chosen as its cover with a plan edit: the page shows it, the files are tagged
    with it as it is, and choosing another (or the release's own) after the make works as for any other tag."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    assert (rel["art_url"], rel["art_full_url"], rel["cover"]) == (None, None, None)
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    plan = client.get(f"/api/jobs/{job_id}/plan").json()
    assert any(c["kind"] == "art" and c["text"].startswith("No cover found") for c in plan["checks"])

    png = make_image(tmp_path / "TEST sleeve.png", 600, 500)
    r = keep_cover(client, job_id, "TEST sleeve.png", png)
    assert r.status_code == 200, r.text
    name = r.json()["name"]
    assert name.startswith("cover-") and name.endswith(".png")
    assert keep_cover(client, job_id, "again.png", png).json()["name"] == name     # the same image, kept once
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: name}}).json()
    rel = plan["releases"][0]
    assert rel["cover"] == name and rel["art_url"].startswith(f"/api/jobs/{job_id}/art/0?v=")
    assert not any(c["kind"] == "art" for c in plan["checks"])        # it has one now
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "done" and job["art_url"] == rel["art_url"]      # made already: it stays so
    full = client.get(rel["art_full_url"])
    assert full.content == png and full.headers["content-type"] == "image/png"
    small = client.get(rel["art_url"])
    assert small.headers["content-type"] == "image/jpeg"
    (tmp_path / "small.jpg").write_bytes(small.content)
    assert art.image_size(tmp_path / "small.jpg") == (400, 333)            # its shape kept, not cropped

    assert approve_replacement(client, f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    made = client.app.state.jobs.plan(job_id)
    assert all(apic(it.file) == (png, "image/png") for it in made.items)

    # Another (the rip stays made), then the first again: the files' cover is back, its file still kept.
    jpg = make_image(tmp_path / "TEST other.jpg", 300, 300)
    other = keep_cover(client, job_id, "TEST other.jpg", jpg).json()["name"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: other}}).json()
    assert plan["releases"][0]["cover"] == other and plan["releases"][0]["art_url"] != rel["art_url"]
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "done"
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: name}}).json()
    assert plan["releases"][0]["cover"] == name and client.get(plan["releases"][0]["art_full_url"]).content == png
    # The release's own: it has none here.
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: None}}).json()
    assert (plan["releases"][0]["cover"], plan["releases"][0]["art_url"]) == (None, None)


def test_what_isnt_taken_as_a_cover(client, tmp_path):
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    for name, data, problem in [
        ("TEST cover.webp", b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(64), "TEST cover.webp isn't an image Leadertape can read"),
        ("TEST notes.jpg", b"Artist: TEST Artist\n", "TEST notes.jpg isn't an image Leadertape can read"),
        ("TEST broken.jpg", b"\xff\xd8\xff\xe0" + bytes(64), "TEST broken.jpg can't be read"),
        ("TEST huge.jpg", b"\xff\xd8\xff" + bytes(20 * 1024 ** 2), "TEST huge.jpg is over 20 MB"),
    ]:
        r = keep_cover(client, job_id, name, data)
        assert r.status_code == 400 and problem in r.json()["detail"], (name, r.text)
    folder = client.app.state.jobs.folder(job_id)
    assert not [p for p in folder.iterdir() if "cover" in p.name]           # nothing left behind
    for name in ("cover-0123456789abcdef.png", "../plan.json", "job.json"):
        r = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: name}})
        assert r.status_code == 400 and "isn't in this rip's folder" in r.json()["detail"]
    png = make_image(tmp_path / "TEST sleeve.png", 64, 64)
    name = keep_cover(client, job_id, "TEST sleeve.png", png).json()["name"]
    r = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {"no-such-release": name}})
    assert r.status_code == 400
    assert client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]["cover"] is None


def test_an_upload_over_100_mb_isnt_kept(client, monkeypatch):
    monkeypatch.setattr("leadertape.server.routes.rip.MAX_COVER_UPLOAD", 1000)
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    r = keep_cover(client, job_id, "TEST scan.tiff", bytes(2000))
    assert r.status_code == 400 and "TEST scan.tiff is over 100 MB" in r.json()["detail"]
    assert not [p for p in client.app.state.jobs.folder(job_id).iterdir() if "cover" in p.name]


@pytest.mark.parametrize("name, ext", [("TEST photo.heic", ".jpg"), ("TEST photo.webp", ".jpg"),
                                       ("TEST art.gif", ".png")])
def test_any_image_can_be_chosen_as_a_cover(client, tmp_path, name, ext):
    """An image that isn't a JPEG or PNG is made into one as it's kept, and the files are tagged with that."""
    from test_covers import other_image
    data = other_image(tmp_path / name).read_bytes()
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    r = keep_cover(client, job_id, name, data)
    assert r.status_code == 200, r.text
    kept = r.json()["name"]
    assert kept.startswith("cover-") and kept.endswith(ext)
    folder = client.app.state.jobs.folder(job_id)
    assert [p.name for p in folder.iterdir() if "cover" in p.name] == [kept]   # nothing else left behind
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: kept}})
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    mime = {".jpg": "image/jpeg", ".png": "image/png"}[ext]
    made = client.app.state.jobs.plan(job_id)
    assert all(apic(it.file) == ((folder / kept).read_bytes(), mime) for it in made.items)


def test_each_release_has_its_own_cover(client, tmp_path):
    job_id = start(client, tracklist_text="Artist: TEST Artist\nAlbum: TEST EP\n\nA1  First   0:35\n\n"
                                          "Artist: TEST Other\nAlbum: TEST LP\n\nB1  Second  0:20\n")
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    first, second = client.get(f"/api/jobs/{job_id}/plan").json()["releases"]
    png = make_image(tmp_path / "TEST sleeve.png", 64, 64)
    name = keep_cover(client, job_id, "TEST sleeve.png", png).json()["name"]
    plan = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {second["id"]: name}}).json()
    assert [r["cover"] for r in plan["releases"]] == [None, name]
    assert plan["releases"][1]["art_url"].startswith(f"/api/jobs/{job_id}/art/1?")
    assert client.get(f"/api/jobs/{job_id}").json()["art_url"] is None      # the list shows the first's
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    items = client.app.state.jobs.plan(job_id).items
    assert [apic(it.file) for it in items] == [None, (png, "image/png")]


def test_the_reports_covers_are_the_ones_the_files_were_made_with(client, tmp_path):
    """Chosen again after the make, a release's cover is the new one on the page, but the report keeps the one
    the files were tagged with."""
    job_id = start(client)
    assert wait(client, job_id, ("review", "failed"))["status"] == "review"
    rel = client.get(f"/api/jobs/{job_id}/plan").json()["releases"][0]
    png = make_image(tmp_path / "TEST sleeve.png", 64, 64)
    first = keep_cover(client, job_id, "TEST sleeve.png", png).json()["name"]
    client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: first}})
    assert client.post(f"/api/jobs/{job_id}/render").status_code == 200
    assert wait(client, job_id, ("done", "failed"))["status"] == "done"
    jpg = make_image(tmp_path / "TEST other.jpg", 32, 32)
    other = keep_cover(client, job_id, "TEST other.jpg", jpg).json()["name"]
    now = client.patch(f"/api/jobs/{job_id}/plan", json={"covers": {rel["id"]: other}}).json()["releases"][0]

    reported = client.get(f"/api/jobs/{job_id}/report/data").json()["releases"][0]["art_url"]
    assert "made=1" in reported and reported != now["art_url"]
    assert client.get(reported + "&size=full").content == png
    assert client.get(now["art_full_url"]).content == jpg
