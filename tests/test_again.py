"""The same video for another visit: "Looks like you've already uploaded this. Transfer
previous matches?" Yes carries the person's verdicts over, No starts clean (pmg 2026-12-15)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
from crategoblin.web.store import EARLIER
from crategoblin.web.worker import Worker
from test_repeat import finished
from test_web import DATA, FIX, make, stub_runner

JS = Path(__file__).parent.parent / "src/crategoblin/web/static/capture.js"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")


def ruled_on(tmp_path):
    app, c = make(tmp_path)
    store, first = app.state.store, finished(app, c)
    recs = json.loads((FIX / "web_ranked.json").read_text())
    (store.run_dir(first) / "predictions_claude.json").write_text(json.dumps(
        [{"t": r["t"], "crop": r.get("crop"), "artist": r["artist"], "title": r["title"]}
         for r in recs]))
    key = f"{recs[0]['t']:g}"
    store.rate("", first, key, 1, {"kind": recs[0]["kind"], "id": str(recs[0]["id"]),
                                   "t": recs[0]["t"], "pick": "r42"})
    store.mark("", first, key, "missed", "1", recs[0], "look again")
    (store.dir(first) / "added.json").write_text("[]")
    return app, c, store, first, key


def test_yes_carries_verdicts_marks_and_added_records(tmp_path):
    _, c, store, first, key = ruled_on(tmp_path)
    hit = c.get("/lookup", params={"name": "IMG_1.MOV", "size": len(DATA)}).json()
    assert hit["again"] and hit["job"] == first
    r = c.post(f"/jobs/{first}/again", data={"transfer": "1"})
    new = r.json()["job"]
    job = store.get(new)
    assert r.status_code == 201 and (job.status, job.carried) == ("queued", first)
    assert store.video(job).read_bytes() == DATA
    got = store.db.execute("select rkey, verdict, pick, origin from ratings where job = ?",
                           (new,)).fetchall()
    assert got == [(key, 1, "r42", EARLIER)]
    assert store.marks("", new, "missed")[key]["note"] == "look again"
    assert (store.dir(new) / "added.json").exists()
    kept = json.loads((store.run_dir(new) / "ruled.json").read_text())["entries"]
    assert [f"{e['t']:g}" for e in kept] == [key]
    Worker(store, stub_runner).run_one()
    assert store.get(new).status == "done"


def test_no_starts_clean_and_nothing_is_carried_unasked(tmp_path):
    _, c, store, first, _ = ruled_on(tmp_path)
    assert c.post(f"/jobs/{first}/again", data={}).status_code == 400
    new = c.post(f"/jobs/{first}/again", data={"transfer": "0"}).json()["job"]
    assert store.get(new).carried == "" and store.get(new).status == "queued"
    for table in ("ratings", "marks"):
        assert store.db.execute(f"select count(*) from {table} where job = ?",
                                (new,)).fetchone() == (0,)
    assert not (store.dir(new) / "added.json").exists()
    assert not (store.run_dir(new) / "ruled.json").exists()
    # the first upload keeps its verdicts, and stays the one a third try is offered
    assert len(store.reviewed("", first)) == 1
    assert store.same_video("", name="IMG_1.MOV", size=len(DATA)).id == first


def test_someone_elses_upload_cannot_be_taken_over(tmp_path):
    _, c, store, first, _ = ruled_on(tmp_path)
    store.update(first, owner="alice@example.com")
    assert c.post(f"/jobs/{first}/again", data={"transfer": "1"}).status_code == 404


@pytest.mark.skipif(CHROME is None, reason="no browser here")
@pytest.mark.parametrize("button,sent", [("1", "transfer=1"), ("0", "transfer=0")])
def test_the_question_is_asked_once_and_sends_the_answer(tmp_path, button, sent):
    page = tmp_path / "p.html"
    page.write_text(f"""<!doctype html><input type=file id=file multiple><ul id=queue></ul><pre id=o></pre>
<script>window.VISIT="v2"; window.cgAwake=function(){{}};
var calls=[]; window.fetch=function(u,o){{calls.push(u+" "+((o&&o.body)||""));
 var j=u.indexOf("/lookup")===0?{{url:"/jobs/a/results?seen=1",job:"a",visit:"v1",again:true,what:"x"}}:{{}};
 return Promise.resolve({{ok:true,status:201,json:function(){{return Promise.resolve(j)}}}})}};</script>
<script>{JS.read_text()}</script><script>
var d=new DataTransfer(); d.items.add(new File(["abc"],"IMG_1.MOV")); var i=document.getElementById("file");
i.files=d.files; i.dispatchEvent(new Event("change"));
setTimeout(function(){{var q=document.querySelector(".again"); calls.push("ASKED "+q.innerText+" n="+document.querySelectorAll(".again").length);
 q.querySelector("[data-v='{button}']").click();
 setTimeout(function(){{document.getElementById("o").textContent=calls.join("\\n")+"\\nleft="+document.querySelectorAll("#queue li").length}},300)}},300);
</script>""")
    out = subprocess.run([CHROME, "--headless", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'c'}", "--virtual-time-budget=3000",
                          "--dump-dom", page.as_uri()],
                         capture_output=True, text=True, timeout=60, check=False).stdout
    log = re.search(r'<pre id="o">(.*?)</pre>', out, re.DOTALL).group(1)
    assert "already uploaded this. Transfer previous matches?" in log and "n=1" in log
    posts = [x for x in log.splitlines() if x.startswith("/jobs/a/again")]
    assert len(posts) == 1 and sent in posts[0] and "visit=v2" in posts[0]
    assert "/files" not in log and "left=0" in log  # nothing is sent again
