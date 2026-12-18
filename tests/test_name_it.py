""""Name it" on a record without a name fills in the app's guess and searches it, and saves
nothing until a match or a choice is tapped: the real Review page in a real browser."""
import json
import os
import re
import shutil
import subprocess
import time

import pytest

pytest.importorskip("jwt")
from crategoblin.web.review import guess
from test_accounts import ALICE
from test_review_queue import crate

CHROME = shutil.which("google-chrome") or shutil.which("chromium")


def test_the_guess_is_split_and_only_for_rows_without_a_name():
    assert guess({"why": ["seen, not named", "may say: Joe E. Parks – Songs"]}) == {
        "artist": "Joe E. Parks", "title": "Songs"}
    assert guess({"why": ["may say: Perfect for Dancing"]}) == {
        "artist": "", "title": "Perfect for Dancing"}
    assert guess({"why": ["seen, not named"]}) == {}
    assert guess({"title": "Named", "why": ["may say: A – B"]}) == {}


def drive(tmp_path, steps, said="Joe E. Parks – Songs from the Southland", full=True,
          at=(7.0, 9.0), n=1, size="800,600"):
    """The log of every request and what the card showed, after running `steps` on it."""
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([{**recs[0], "t": t, "artist": "", "title": "", "kind": "read",
                              "id": f"t{t * 10:g}", "check": True, "value": None, "tier": "",
                              "why": ["seen, not named", f"may say: {said}"]} for t in at]))
    os.utime(f, (time.time() + 5,) * 2)
    html = c.get("/review?show=unnamed", headers=ALICE).text
    stub = """<script>var calls=[], FULL=@@;
window.fetch=function(u,o){var b=(o&&o.body)||""; if(/fixsearch|closest|rate|mark|unknown/.test(u)) calls.push(u.replace(/.*\\//,"")+" "+b);
 var q=decodeURIComponent((u.split("q=")[1]||"")), hit={ref:"m5",master:true,artist:"Joe E. Parks",title:"Hit for "+q,fmt:"LP"};
 if(/alike/.test(u)) return Promise.resolve({ok:false});
 var r=(/ - /.test(q)&&!FULL)||!q?[]:Array.from({length:NN},function(_,i){return Object.assign({},hit,{ref:"m"+(5+i)})});
 var g=[{head:"Nothing fits the whole guess. The closest:",results:[hit]},{head:"Others with a title like it:",results:[hit]}];
 return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve(/closest/.test(u)?{groups:g}:{results:r})}})};</script>""".replace("@@", "true" if full else "false").replace("NN", str(n))
    html = html.replace("<head>", "<head>" + stub, 1).replace("</body>", """<pre id=o></pre><script>
var $=function(s){return document.querySelector(s)}, nameIt=$('.rv-btns [data-v="-1"]');
function log(){ calls.push("BOX "+$("[name=correction]").value+"|guess="+!$(".rv-guess").hidden+"|open="+!$(".rv-wrong").hidden
 +"|items="+document.querySelectorAll(".fm-item:not(.fm-typed)").length+"|heads="+[].map.call(document.querySelectorAll(".fm-head"),function(x){return x.textContent}).join(";")
 +"|left="+$(".rv").hidden); }
var steps=[@@], i=0; (function go(){ if(i<steps.length){ steps[i++](); setTimeout(go,400);} else $("#o").textContent=calls.join("\\n"); })();
</script></body>""".replace("@@", ",".join(f"function(){{{s}}}" for s in steps)))
    page = tmp_path / "p.html"
    page.write_text(html)
    out = subprocess.run([CHROME, "--headless", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'c'}", "--virtual-time-budget=8000",
                          f"--window-size={size}",
                          "--dump-dom", page.as_uri()],
                         capture_output=True, text=True, timeout=60, check=False).stdout
    log = re.search(r'<pre id="o">(.*?)</pre>', out, re.DOTALL).group(1).replace("&amp;", "&")
    return log.splitlines()


def saved(log):
    return [x for x in log if re.match(r"(rate|mark|unknown) ", x)]


needs_browser = pytest.mark.skipif(CHROME is None, reason="no browser here")


@needs_browser
def test_name_it_searches_the_guess_and_saves_only_what_is_picked(tmp_path):
    log = drive(tmp_path, ["nameIt.click()", "log()", "$('.fm-item').click()", "log()",
                           "calls.push('NOW'); $('.fm-use').click()", "log()",
                           "$('.rv-toast button').click()"])
    box = "BOX Joe E. Parks - Songs from the Southland|guess=true|open=true|items=1|heads=|left="
    assert log[0].startswith("fixsearch?q=Joe%20E.%20Parks%20-%20Songs") and log[1] == box + "false"
    assert saved(log[:log.index("NOW")]) == []            # opened, searched, looked at: not saved
    after = saved(log)
    assert "verdict=-1" in after[0] and "pick=m5" in after[0] and "left=true" in log[-2]
    assert "verdict=0" in after[1] and len(after) == 2    # Undo: waiting again, no answer kept


@needs_browser
def test_clear_empties_the_guess_and_closing_saves_nothing(tmp_path):
    log = drive(tmp_path, ["nameIt.click()", "$('.rv-clear').click()", "log()", "nameIt.click()", "log()"])
    assert "BOX |guess=false|open=true|items=0|heads=|left=false" in log
    assert log[-1] == "BOX |guess=false|open=false|items=0|heads=|left=false" and saved(log) == []


@needs_browser
def test_a_partial_fit_is_called_one(tmp_path):
    log = drive(tmp_path, ["nameIt.click()", "log()"], full=False)
    assert "items=2|heads=Nothing fits the whole guess. The closest:;Others with a title like it:" in log[-1]
    assert saved(log) == []
    asked = next(x for x in log if x.startswith("closest?"))
    assert "artist=Joe+E.+Parks" in asked and "title=Songs+from" in asked


@needs_browser
@pytest.mark.parametrize("act,first", [("dunno", "rate "), ("unknown", "unknown ")])
def test_the_plain_choices_still_take_it_off_the_list(tmp_path, act, first):
    log = drive(tmp_path, ["nameIt.click()", f"$('[data-act={act}]').click()", "log()"])
    got = saved(log)
    assert got[0].startswith(first) and "verdict=-1" in got[-1] and "left=true" in log[-1]


@needs_browser
def test_two_boxes_opened_at_once_each_show_their_own_matches(tmp_path):
    log = drive(tmp_path, [("document.querySelectorAll('.rv-btns [data-v=\"-1\"]').forEach(function(b){b.click()});"
                           "calls.push('WAIT '+document.querySelectorAll('.fm-none').length)"),
                           ("calls.push('EACH '+[].map.call(document.querySelectorAll('.rv'),function(r){"
                           "return r.querySelectorAll('.fm-item:not(.fm-typed)').length}).join())")], full=False)
    assert "WAIT 2" in log and log[-1] == "EACH 2,2" and saved(log) == []


@needs_browser
@pytest.mark.parametrize("act", ["dunno", "unknown"])
def test_the_next_record_is_at_the_top_after_an_answer_and_undo_comes_back(tmp_path, act):
    """It used to scroll before the answered card went, and ended one record too far."""
    where = ("calls.push('TOP '+[].filter.call(document.querySelectorAll('.rv'),function(r){"
             "var b=r.getBoundingClientRect(); return !r.hidden&&b.top>=0&&b.top<120})"
             ".map(function(r){return r.dataset.rkey}).join()+' '+$('.chips [aria-current]').textContent)")
    log = drive(tmp_path, ["document.querySelectorAll('.rv-pics').forEach(function(p){p.style.height='900px'});"
                           + "nameIt.click()", f"$('[data-act={act}]').click()", where,
                           "$('.rv-toast button').click()", where,
                           "nameIt.click()", "log()"], at=(7.0, 9.0, 11.0, 13.0))
    tops = [x for x in log if x.startswith("TOP ")]
    assert tops == ["TOP 9.0 Everything else (3)", "TOP 7.0 Everything else (4)"]
    assert "|guess=true|open=true|items=1|" in log[-1]  # undone: the guess is filled in again


@needs_browser
@pytest.mark.parametrize("row,button", [("none", ".rv-btns [data-row]"),
                                        ("repeat", ".rv-as[data-row=repeat]"), ("after", ".rv-as[data-row=after]")])
def test_one_tap_takes_a_card_off_and_undo_brings_it_back(tmp_path, row, button):
    near = "calls.push('NEAR '+$('[data-near$=\"-9.0\"] b').textContent)"
    second = f"document.querySelectorAll('.rv')[1].querySelector('{button}').click()"
    log = drive(tmp_path, [second, "calls.push('LEFT '+document.querySelectorAll('.rv')[1].hidden)", near,
                           "$('.rv-toast button').click()",
                           "calls.push('LEFT '+document.querySelectorAll('.rv')[1].hidden)", near],
                at=(7.0, 9.0, 11.0))
    assert saved(log) == [f"mark rkey=9.0&amp;name=row&amp;value={row}".replace("&amp;", "&"),
                          "mark rkey=9.0&name=row&value="]  # its own state: no verdict with it
    assert [x for x in log if x.startswith("LEFT")] == ["LEFT true", "LEFT false"]
    says = [x for x in log if x.startswith("NEAR")]
    assert says[0] != "NEAR Not named yet" and says[1] == "NEAR Not named yet"


@needs_browser
@pytest.mark.parametrize("size", ["500,800", "1280,720"])
def test_the_confirm_button_is_under_the_tapped_row_and_never_covered(tmp_path, size):
    """pmg, 2026-12-15: "it seems like the first result is it but i cant click it": the button
    opened below the list, behind the tab bar."""
    look = ("var u=$('.fm-use'), r=u.getBoundingClientRect(), x=document.elementFromPoint("
            "r.left+r.width/2, r.bottom-2); calls.push('SEE '+(x===u)+' '+(u.closest('li')==="
            "$('.fm-list').querySelectorAll('li')[%d])+' '+$('.fm-list').querySelectorAll('li.on').length)")
    steps = ["nameIt.click()"]
    for i in (0, 7, 3):
        steps += [f"document.querySelectorAll('.fm-item')[{i}].click()", look % i]
    log = drive(tmp_path, [*steps, "$('.fm-use').click()", "log()"], n=8, size=size)
    assert [x for x in log if x.startswith("SEE")] == ["SEE true true 1"] * 3
    assert len(saved(log)) == 1 and "pick=m8" in saved(log)[0] and log[-1].endswith("left=true")


LIST = """
window.N=@@; window.fetch=function(u,o){ if(o&&o.method==='POST') calls.push(u.replace(/.*\\//,'')+' '+o.body); var d={}, rows=[];
 for(var i=0;i<N;i++) rows.push({ref:'r'+(10+i),release_id:10+i,artist:'Gary Crosby',title:'And Friend',fmt:'7"'});
 rows.push({ref:'m5',master:true,artist:'Ed Ames',title:'2001',fmt:'LP'},{ref:'r6',release_id:6,artist:'Sauro',title:'Il Tempo',fmt:'7"'});
 if(/fixsearch/.test(u)) d={results:rows};
 if(/alike/.test(u)){ var each={}; rows.slice(0,N).forEach(function(c){each[c.ref]={about:'x',line:'Line '+c.ref,note:'',more:'All of its notes',
   matrix:'S1',have:1,want:2,price:'$1',pictures:1,id:c.ref.slice(1)}}); d={head:N+' Discogs entries for X',either:'m9',each:each}; }
 if(/beside/.test(u)) d={r10:{n:1,mine:'a.jpg',where:'ED 2001 bottom left',fits:true}};
 return Promise.resolve({ok:true,status:200,json:function(){return Promise.resolve(d)}})}; nameIt.click()"""
COUNT = """calls.push('COUNT '+['.fm-group','.fm-one','.fm-pair','.fm-one .fm-use','.fm-one .fm-out','.fm-one .fm-more',
 '.fm-cant','.fm-preview','.fm-item:not(.fm-typed)'].map(function(s){return document.querySelectorAll('.rv:first-child '+s).length}).join())"""


@needs_browser
@pytest.mark.parametrize("size", ["500,844", "1280,800"])
@pytest.mark.parametrize("n", [2, 3, 0])
def test_entries_that_read_the_same_show_each_thing_once(tmp_path, n, size):
    """One header, then per entry one photo pair, one link, one notes fold and one button; the
    others stay ordinary rows. A list searched twice does not show any of it twice."""
    again = "$('[name=correction]').dispatchEvent(new Event('input',{bubbles:true}))"
    log = drive(tmp_path, [LIST.replace("@@", str(n)), again, "0", "0", "0", "0", COUNT,
                           "calls.push('FITS '+document.querySelectorAll('.rv:first-child .fm-one.fits').length)"],
                size=size)
    some = int(n > 0)
    assert f"COUNT {some},{n},{n},{n},{n},{n},{some},0,2" in log
    assert f"FITS {some}" in log and saved(log) == []


@needs_browser
def test_use_this_one_saves_that_entry_in_one_tap(tmp_path):
    log = drive(tmp_path, [LIST.replace("@@", "2"), "0", "0", "0",
                           "document.querySelectorAll('.fm-one .fm-use')[1].click()", "0"])
    got = saved(log)
    assert len(got) == 1 and got[0].startswith("rate ") and "pick=r11" in got[0]


SWIPE = """window.sw=function(a,b,down){var el=document.querySelector('.rv [data-row="none"]');
 function t(x,y){return new Touch({identifier:1,target:el,clientX:x,clientY:y})}
 el.dispatchEvent(new TouchEvent('touchstart',{bubbles:true,touches:[t(a,300)],changedTouches:[t(a,300)]}));
 el.dispatchEvent(new TouchEvent('touchend',{bubbles:true,touches:[],changedTouches:[t(b,300+(down||0))]})); el.click();
 calls.push('AT '+[].map.call(document.querySelectorAll('.rv'),function(r){return /rv-from/.test(r.className)?1:0}).join('')
  +' hidden '+document.querySelectorAll('.rv[hidden]').length)}"""


@needs_browser
def test_a_swipe_only_moves_to_the_next_card(tmp_path):
    """Even when it starts and ends on Discard; a short or a downward one is no swipe."""
    log = drive(tmp_path, [SWIPE, "sw(300,90)"], size="500,844")
    assert "AT 01 hidden 0" in log and saved(log) == []
    log = drive(tmp_path / "b", [SWIPE, "sw(300,270)"], size="500,844")
    assert "AT 01 hidden 0" not in log and saved(log)      # a tap that slid a little is still a tap


@needs_browser
@pytest.mark.parametrize("show", ["?show=rest", "?show=unnamed"])
def test_not_a_record_is_in_view_and_tappable_at_phone_width(tmp_path, show):
    """pmg, 2026-12-17: a named card (the back of the crate read as "Ruth Brown") had no way to
    say it is no record without Wrong first. Each card shows it, not under the tab bar."""
    app, c, job, recs = crate(tmp_path)
    f = app.state.store.run_dir(job) / "ranked.json"
    f.write_text(json.dumps([
        {**recs[0], "t": 5.0, "title": "Ruth Brown", "artist": "Ruth Brown", "check": True,
         "why": ["no title read", "name only", "unsure match"]},
        {**recs[0], "t": 8.0, "id": "t80", "artist": "", "title": "", "kind": "read",
         "check": True, "value": None, "tier": "", "why": ["seen, not named"]}]))
    os.utime(f, (time.time() + 5,) * 2)
    html = c.get(f"/review{show}", headers=ALICE).text
    assert 'class="rv-out"' in html
    html = html.replace("</body>", """<pre id=o></pre><script>setTimeout(function(){var out=[];
document.querySelectorAll('.rv:not([hidden])').forEach(function(card){var b=card.querySelector('.rv-out');
 if(!b){out.push('MISSING');return;} b.scrollIntoView({block:'center'}); var r=b.getBoundingClientRect(),
 x=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);
 out.push('OUT '+(x===b)+' '+b.textContent+' '+Math.round(r.height));});
document.getElementById('o').textContent=out.join('\\n');},500);</script></body>""")
    page = tmp_path / "p.html"
    page.write_text(html)
    out = subprocess.run([CHROME, "--headless", "--no-sandbox", "--disable-gpu",
                          f"--user-data-dir={tmp_path / 'c'}", "--virtual-time-budget=4000",
                          "--window-size=390,844", "--dump-dom", page.as_uri()],
                         capture_output=True, text=True, timeout=60, check=False).stdout
    log = re.search(r'<pre id="o">(.*?)</pre>', out, re.DOTALL).group(1).splitlines()
    assert log and all(x.startswith("OUT true Not a record") for x in log), log
    assert all(int(x.split()[-1]) >= 40 for x in log), log


@needs_browser
@pytest.mark.parametrize("size", ["390,844", "1280,800"])
def test_name_it_keeps_the_card_in_place_with_its_picture(tmp_path, size):
    """pmg, 2026-12-18: "if i tap name it, something scrolljacks me and takes me to a differnt
    part of the page and the images dissapear". The page stays where it is and the picture of
    the record is in view while naming."""
    look = ("var c=document.querySelectorAll('.rv')[1], p=c.querySelector('.rv-wrong:not([hidden]) .rv-wrong-pic')"
            "||c.querySelector('.rv-pics img'), r=p.getBoundingClientRect();"
            "calls.push('AT '+Math.round(scrollY)+' '+(r.bottom>0&&r.top<innerHeight)+' '+p.className+' '+Math.round(r.top))")
    log = drive(tmp_path, ["document.querySelectorAll('.rv')[1].scrollIntoView({block:'start'})", look,
                           "document.querySelectorAll('.rv')[1].querySelector('.rv-btns [data-v=\"-1\"]').click()",
                           look, "calls.push('WAIT')", look],
                at=(7.0, 9.0, 11.0, 13.0), size=size)
    at = [x.split() for x in log if x.startswith("AT")]
    assert len(at) == 3, log
    y0 = int(at[0][1])
    half = int(size.split(",")[1]) // 2  # a card with "It's ..., not on Discogs" is taller
    assert all(abs(int(a[1]) - y0) <= half for a in at[1:]), at  # no jump to another part
    assert all(a[2] == "true" for a in at), at                     # its picture stays in view
    assert at[1][3] == "rv-wrong-pic" and saved(log) == []


@needs_browser
def test_it_is_what_was_read_not_on_discogs_in_one_tap_at_phone_width(tmp_path):
    """pmg, 2026-12-18: records read right that Discogs has not got (Joe E. Parks, Songs From The
    Southland) needed the whole name typed. One tap saves the reading as the name, no link."""
    log = drive(tmp_path, [("var b=$('.rv-asread'); b.scrollIntoView({block:'center'});"
                           "var r=b.getBoundingClientRect();"
                           "calls.push('SEE '+(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===b)+' '+b.textContent);"
                           "b.click()"), "log()"], size="390,844")
    assert log[0].startswith("SEE true It's “Joe E. Parks – Songs from the Southland”, not on Discogs"), log
    got = saved(log)
    assert "verdict=-1" in got[0] and "correction=Joe%20E.%20Parks%20-%20Songs%20from%20the%20Southland" in got[0]
    assert "pick" not in got[0]
    assert got[1].startswith("unknown t=") and "name=Joe%20E.%20Parks" in got[1]
    assert log[-1].endswith("left=true")


@needs_browser
def test_not_on_discogs_in_the_box_saves_the_text_there_as_the_name(tmp_path):
    log = drive(tmp_path, ["nameIt.click()",
                           "$('[name=correction]').value='Joe E. Parks - Songs From The Southland No. 2'",
                           "$('[data-act=unknown]').click()", "log()"])
    got = saved(log)
    assert got[0].startswith("unknown t=") and "name=Joe%20E.%20Parks" in got[0]
    assert "verdict=-1" in got[1] and "correction=Joe%20E.%20Parks%20-%20Songs%20From%20The%20Southland%20No.%202" in got[1]
