"""Guided pressing check (price/guide.py): the cheapest check that splits the sought-after
edition from the rest, one at a time, stopping when no sought-after pressing remains; on the
record's sheet, tap by tap, ending in the same pressing mark as the edition buttons."""
import json
import os
import re
import shutil
import subprocess
import time

import pytest

from crategoblin.price import guide
from crategoblin.price.pressing import Pressing

CFG = {"home_countries": ["US"], "long_shot_formats": ["Promo", "Test Pressing"],
       "guide_depth": 4, "guide_min_gain": 0.05, "guide_options": 6, "guide_same_years": 2,
       "guide_sure_share": 0.9}


def p(id, label, catno, year, country, fmt="LP, Album", have=10):
    return Pressing(id, label, catno, year, country, fmt, have, 5)


def rel(table):
    return lambda rid: table.get(rid)


def walk(node, *answers):
    """Follow the answers by their button labels ("?" = Can't see it)."""
    for a in answers:
        node = node["unsure"] if a == "?" else next(o["next"] for o in node["options"]
                                                     if o["label"] == a)
    return node


LOGOS = [p("1", "Audio House", "AHSPL 113L74", 1974, "US", have=35),
         p("2", "Out-Sider", "OSR025", 2014, "Spain", "LP, Album, Reissue", have=79)]
LOGOS_D = {"2": {"identifiers": [{"type": "Barcode", "value": "4 040824 084172"}]}}


def test_logos_asks_the_label_on_the_cover_first_and_ends_at_once():
    g = guide.build(LOGOS, LOGOS[0], LOGOS[1], rel(LOGOS_D), CFG, "1974 original",
                    "2014 reissue")
    t = g["tree"]
    assert t["ask"] == "label" and {o["label"] for o in t["options"]} == {"Audio House", "Out-Sider"}
    assert walk(t, "Audio House") == {"end": "up", "say": "That's the 1974 original.", "share": 1.0}
    assert walk(t, "Out-Sider")["end"] == "common"
    # can't see the label: the spine's catalog number, then where it was made, then the barcode
    assert walk(t, "?")["ask"] == "catno" and walk(t, "?", "?")["ask"] == "country"
    assert walk(t, "?", "?", "?", "?")["end"] == "hold"


def test_the_common_edition_is_never_the_sought_after_one_though_its_number_is_the_same():
    """The Diamonds: Wing MGW-12114 US ($30) beside Wing MGW 12114 Canada ($5)."""
    ps = [p("1", "Wing Records", "MGW-12114", 1959, "US", "LP, Album, Mono"),
          p("2", "Wing Records", "MGW 12114", 1959, "Canada", "LP, Album, Mono", have=40)]
    g = guide.build(ps, ps[0], ps[1], rel({}), CFG, "1959 US mono", "1959 Canada mono")
    t = g["tree"]
    assert t["ask"] == "country"
    assert walk(t, "Canada")["end"] == "common" and walk(t, "US")["end"] == "up"


def test_pressings_alike_in_all_but_the_runout_are_told_by_the_runout_typed():
    ps = [p("1", "Verve", "V-1", 1956, "US", "LP, Mono"),
          p("2", "Verve", "V-1", 1964, "US", "LP, Mono, Reissue", have=10)]
    d = {"1": {"identifiers": [{"type": "Matrix / Runout", "value": "50032-1A"}]},
         "2": {"identifiers": [{"type": "Matrix / Runout", "value": "50032-RE-2"}]}}
    g = guide.build(ps, ps[0], ps[1], rel(d), CFG, "1956 original", "1964 reissue")
    t = g["tree"]
    assert t["ask"] == "runout" and t["typed"]
    assert sorted((r["m"], r["up"]) for r in t["runouts"]) == [
        (["500321a"], True), (["50032re2"], False)]
    assert t["unsure"]["end"] == "hold" and "50%" in t["unsure"]["say"]


def test_no_guide_when_nothing_visible_tells_them_apart():
    ps = [p("1", "Verve", "V-1", 1956, "US"), p("2", "Verve", "V-1", 1964, "US")]
    assert guide.build(ps, ps[0], ps[1], rel({}), CFG) is None


def test_promos_and_other_countries_are_left_out_of_the_pool():
    ps = [*LOGOS, p("3", "Audio House", "AHSPL 113L74", 1974, "US", "LP, Promo"),
          p("4", "Out-Sider", "OSR025", 2014, "Germany")]
    assert [q.id for q in guide.pool(ps, ps[0], ps[1], CFG)] == ["1", "2"]


def test_facts_read_label_and_vinyl_colours_and_barcodes():
    q = p("1", "Argo", "LP-757", 1965, "US", "LP, Album, Mono")
    f = guide.facts(q, {"formats": [{"descriptions": ["LP", "Mono"], "text": "Grey Labels"}]})
    assert f["disc"] == "grey" and f["vinyl"] == "black" and f["barcode"] == "no"
    assert f["sound"] == "mono" and f["catno"] == "lp757"
    q2 = p("2", "DOL", "X1", 2021, "Europe")
    f2 = guide.facts(q2, {"formats": [{"descriptions": ["LP"], "text": "Orange / Green, 180g"}],
                          "identifiers": [{"type": "Barcode", "value": "8 89397 05043 6"}]})
    assert f2["vinyl"] == "orange" and f2["barcode"] == "yes" and f2["disc"] is None


def test_names_are_not_said_twice():
    assert guide.display({"name": "A&M Records", "choice": "A&M Records SP-5061"}) == \
        "A&M Records SP-5061"
    assert guide.display({"name": "1974 original", "choice": "Audio House AHSPL 113L74"}) == \
        "1974 original (Audio House AHSPL 113L74)"


def test_the_album_guide_is_cached_and_used_again(tmp_path):
    row = {"t": 9.0, "kind": "master", "id": 753633, "check_pressing": True,
           "editions": [{"id": "1", "role": "up", "name": "1974 original", "choice": "Audio House"},
                        {"id": "2", "role": "common", "name": "2014 reissue", "choice": "Out-Sider"}]}
    g = guide.for_row(row, LOGOS, rel(LOGOS_D), CFG, tmp_path)
    assert guide.path(tmp_path, 753633, "1").exists()
    assert guide.for_row(row, [], rel({}), CFG, tmp_path) == g   # from the cache
    recs = [dict(row)]
    (tmp_path / guide.RUN_FILE).write_text(json.dumps({"9.0": g}))
    guide.attach(tmp_path, recs, True, {"753633": [{"text": "a red cover"}]})
    assert recs[0]["guide"]["tree"] == g["tree"] and recs[0]["guide"]["up"] == "1"
    assert recs[0]["guide"]["tells"] == ["a red cover"] and "guide_any" not in recs[0]
    other = [dict(row, editions=[{"id": "7", "role": "up"}])]   # a different upside now
    guide.attach(tmp_path, other, True)
    assert "guide" not in other[0] and "guide_any" not in other[0]
    answered = [dict(row, check_pressing=False, editions=[])]   # answered: on demand only
    guide.attach(tmp_path, answered, True)
    assert "guide" not in answered[0] and answered[0]["guide_any"]["tree"] == g["tree"]


def test_on_demand_the_dearest_plain_pressing_is_told_from_its_common_copy(tmp_path):
    row = {"t": 7.6, "kind": "master", "id": 753633, "check_pressing": False}
    var = {"id": "753633", "options": [
        {"id": "9", "kind": "promo", "value": 365.0, "editions": [
            {"id": "9", "role": "up", "name": "promo"}, {"id": "2", "role": "common", "name": "x"}]},
        {"id": "1", "kind": "", "value": 222.0, "editions": [
            {"id": "1", "role": "up", "name": "1974 original", "sold": 222.0},
            {"id": "2", "role": "common", "name": "2014 reissue", "sold": 10.0}]}]}
    assert guide.editions_of(row, var)["up"]["id"] == "1"
    assert guide.long_shot_of(var["options"][0], ["US"]) == "promo"
    assert guide.long_shot_of({"country": "UK"}, ["US"]) == "UK"
    assert guide.long_shot_of({"country": "USA & Canada"}, ["US"]) == ""
    g = guide.for_row(row, LOGOS, rel(LOGOS_D), CFG, tmp_path, variant=var)
    assert g["tree"]["ask"] == "label" and g["up_price"] == 222.0 and g["shot"] == ""
    alike = [p("1", "Verve", "V-1", 1956, "US"), p("2", "Verve", "V-1", 1964, "US")]
    none = guide.for_row({**row, "id": 5}, alike, rel({}), CFG, tmp_path, variant={**var, "id": "5"})
    assert none["tree"] is None and none["up_name"] == "1974 original"   # said plainly


def test_tells_are_the_owners_own_and_kept_once(tmp_path):
    guide.add_tell(tmp_path, "a@x", 36745, "Blue  Verve label,  silver lettering", 1.0)
    guide.add_tell(tmp_path, "a@x", 36745, "Blue Verve label, silver lettering", 2.0)
    guide.add_tell(tmp_path, "b@x", 36745, "something else", 3.0)
    assert [t["text"] for t in guide.tells_for(tmp_path, "a@x")["36745"]] == [
        "Blue Verve label, silver lettering"]
    assert "a@x" not in (tmp_path / "data" / "guides" / "tells.json").read_text()


# ---- on the sheet, in a real browser -----------------------------------------------------

pytest.importorskip("jwt")
from test_accounts import ALICE
from test_review_queue import crate

CHROME = shutil.which("google-chrome") or shutil.which("chromium")


def sheet_with_guide(tmp_path, on=True):
    app, c, job, recs = crate(tmp_path)
    app.state.flow.guide_on = on
    run = app.state.store.run_dir(job)
    row = {**recs[1], "t": 15.0, "check": False, "kind": "master", "id": 753633,
           "check_pressing": True, "artist": "Logos", "title": "Firesides And Guitars",
           "editions": [{"id": "1", "role": "up", "name": "1974 original", "label": "Audio House",
                         "catno": "AHSPL 113L74", "sold": 222.35, "grade": "VG", "want": 143,
                         "choice": "Audio House AHSPL 113L74"},
                        {"id": "2", "role": "common", "name": "2014 reissue", "label": "Out-Sider",
                         "catno": "OSR025", "sold": 10.65, "grade": "VG", "want": 37,
                         "choice": "Out-Sider OSR025"}]}
    f = run / "ranked.json"
    f.write_text(json.dumps([recs[0], row]))
    g = guide.build(LOGOS, LOGOS[0], LOGOS[1], rel(LOGOS_D), CFG, "1974 original",
                    "2014 reissue")
    (run / guide.RUN_FILE).write_text(json.dumps({"15.0": g}))
    os.utime(f, (time.time() + 5,) * 2)
    return app, c, job


def test_the_sheet_carries_the_guide_only_when_switched_on(tmp_path):
    _app, c, job = sheet_with_guide(tmp_path)
    page = c.get(f"/jobs/{job}/sheet?t=15.0", headers=ALICE).text
    assert 'class="sh-guide"' in page and "Which label name is on the cover?" in page
    _app2, c2, job2 = sheet_with_guide(tmp_path / "off", on=False)
    assert 'class="sh-guide"' not in c2.get(f"/jobs/{job2}/sheet?t=15.0", headers=ALICE).text


@pytest.mark.skipif(CHROME is None, reason="no browser here")
@pytest.mark.parametrize(("taps", "typed", "said", "value"), [
    (["Audio House"], "", "That's the 1974 original.", "1"),
    (["Can't see it"], "osr 025", "Not the 1974 original: priced as the 2014 reissue.", "2"),
])
def test_tapping_through_the_guide_marks_the_pressing(tmp_path, taps, typed, said, value):
    _app, c, job = sheet_with_guide(tmp_path)
    steps = ["document.querySelector('.gd-start').click()"]
    steps += ["[].find.call(document.querySelectorAll('.gd-opts button'),function(b){return b.textContent==="
              + json.dumps(t) + "}).click()" for t in taps]
    if typed:
        steps += ["var i=document.querySelector('.gd-type input'); i.value=" + json.dumps(typed)
                  + "; document.querySelector('.gd-type button').click()"]
    steps += ["calls.push('SAY '+document.querySelector('.gd-say').textContent)",
              "document.querySelector('.gd-end form button').click()"]
    log = "\n".join(drive(tmp_path, c, job, steps))
    assert f"SAY {said}" in log, log
    assert re.search(rf"mark rkey=15\.0&name=pressing&value={value}\b", log), log


@pytest.mark.skipif(CHROME is None, reason="no browser here")
def test_on_demand_with_no_tell_in_the_data_it_says_so_and_keeps_the_owners_own(tmp_path):
    app, c, job = sheet_with_guide(tmp_path)
    run = app.state.store.run_dir(job)
    f = run / "ranked.json"
    recs = json.loads(f.read_text())
    recs[1].update(check_pressing=False, editions=[])
    f.write_text(json.dumps(recs))
    (run / guide.RUN_FILE).write_text(json.dumps({"15.0": {
        "version": guide.VERSION, "up": "1", "common": "2", "tree": None,
        "up_name": "1968 original", "common_name": "1972 reissue", "up_price": 24.59,
        "shot": "UK"}}))
    os.utime(f, (time.time() + 9,) * 2)
    sheet = c.get(f"/jobs/{job}/sheet?t=15.0", headers=ALICE).text
    assert "Check which pressing it is" in sheet and "sh-guide-any" in sheet
    log = drive(tmp_path, c, job, [
        "document.querySelector('.sh-guide-any summary').click()",
        "calls.push('SAY '+document.querySelector('.gd-say').textContent)",
        "calls.push('SHOT '+document.querySelector('.gd-shot').textContent)",
        ("var i=document.querySelector('.gd-tells input'); i.value='Blue Verve label, silver lettering';"
         " document.querySelector('.gd-tells button').click()"),
        "calls.push('LI '+document.querySelector('.gd-tells li').textContent)"])
    said = "\n".join(log)
    assert "SAY Nothing in Discogs' data tells the 1968 original ($24.59 sold-based) from the copy " \
        "as priced here" in said, log
    assert "SHOT A long shot here: the dearer pressing is a UK pressing" in said, log
    assert "tell rkey=15.0&text=Blue+Verve+label%2C+silver+lettering" in log, log
    assert "LI Blue Verve label, silver lettering" in log, log


def drive(tmp_path, c, job, steps):
    """The sheet of 15.0 opened on the crate's page in a real browser, `steps` run on it."""
    sheet = c.get(f"/jobs/{job}/sheet?t=15.0", headers=ALICE).text
    page = c.get(f"/jobs/{job}/results", headers=ALICE).text
    stub = """<script>var calls=[], SHEET=@@;
window.fetch=function(u,o){var b=(o&&o.body)||""; if(/mark|tell/.test(u)) calls.push(u.replace(/.*\\//,"")+" "+b);
 if(/sheet/.test(u)) return Promise.resolve({ok:true,status:200,text:function(){return Promise.resolve(SHEET)}});
 var j=/tell/.test(u)?{tells:[new URLSearchParams(String(b)).get("text")]}:{};
 return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve(j)},text:function(){return Promise.resolve("")}})};
</script>""".replace("@@", json.dumps(sheet).replace("</", "<\\/"))
    steps = ["location.hash='#rec=" + job + "/15.0'", *steps]
    page = page.replace("<head>", "<head>" + stub, 1).replace("</body>", """<pre id=o></pre><script>
var steps=[@@], i=0; (function go(){ if(i<steps.length){ try{steps[i++]();}catch(e){calls.push("ERR "+e)} setTimeout(go,400);} else document.getElementById("o").textContent=calls.join("\\n"); })();
</script></body>""".replace("@@", ",".join(f"function(){{{s}}}" for s in steps)))
    f = tmp_path / "p.html"
    f.write_text(page)
    out = subprocess.run([CHROME, "--headless", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'c'}", "--virtual-time-budget=8000",
                          "--window-size=390,844", "--dump-dom", f.as_uri()],
                         capture_output=True, text=True, timeout=60, check=False).stdout
    log = re.search(r'<pre id="o">(.*?)</pre>', out, re.DOTALL).group(1).replace("&amp;", "&")
    return log.splitlines()


def test_a_twin_of_the_sought_after_edition_counts_only_with_its_own_sold_figure():
    up = p("1", "Wing Records", "MGW-12114", 1959, "US", have=9)
    up.sold = 30.0
    twins = [p("2", "Wing Records", "MGW 12114", 1959, "US", have=111),
             p("3", "Wing Records", "MGW 12114", 1959, "US", have=100)]
    common = p("4", "Wing Records", "MGW 12114", 1959, "Canada", have=144)
    sold = {"2": 5.0, "3": 29.0}
    ok = [guide.sought(q, up, common, 2, CFG, lambda q: sold.get(q.id)) for q in [up, *twins]]
    assert ok == [True, False, True]
    assert guide.sought(twins[0], up, common, 2, CFG, lambda q: None) is False


def test_a_tell_saved_on_the_sheet_comes_back_in_its_guide(tmp_path):
    _app, c, job = sheet_with_guide(tmp_path)
    got = c.post(f"/jobs/{job}/tell", data={"rkey": "15.0", "text": "a red cover"}, headers=ALICE)
    assert got.json() == {"tells": ["a red cover"]}
    assert c.post(f"/jobs/{job}/tell", data={"rkey": "99.0", "text": "x"},
                  headers=ALICE).status_code == 404
    sheet = c.get(f"/jobs/{job}/sheet?t=15.0", headers=ALICE).text
    assert "a red cover" in sheet


def test_a_renamed_record_gets_the_guide_of_the_album_the_owner_picked(tmp_path):
    g = {"version": guide.VERSION, "master": "495256", "up": "1", "common": "2",
         "tree": {"end": "up", "say": "x"}, "up_name": "1973 original"}
    (tmp_path / guide.RUN_FILE).write_text(json.dumps({"13.6": g}))
    row = {"t": 13.6, "kind": "master", "id": 265513, "renamed": True, "fixed_master": 495256,
           "fixed_url": "https://www.discogs.com/sell/list?master_id=495256"}
    recs = [dict(row)]
    guide.attach(tmp_path, recs, True, {"495256": [{"text": "mine"}]})
    assert recs[0]["guide_any"]["up_name"] == "1973 original"
    assert recs[0]["guide_any"]["tells"] == ["mine"]
    other = [dict(row, fixed_master=1)]   # another album picked: not this guide
    guide.attach(tmp_path, other, True)
    assert "guide_any" not in other[0]
    unrenamed = [{"t": 13.6, "kind": "master", "id": 265513}]   # the app's own name
    guide.attach(tmp_path, unrenamed, True)
    assert "guide_any" not in unrenamed[0]
