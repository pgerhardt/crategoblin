"""Navigation, step 1: Dig as the first tab, a gear on each tab's top screen, < that goes
back (nav.js), and one name per thing from words.W (docs/nav-spec.md)."""
import re
from pathlib import Path

from crategoblin.web import flow, push
from crategoblin.web.words import W
from test_player import ALICE_H, crate  # noqa: F401  (fixture)

STATIC = Path(flow.__file__).parent / "static"
TEMPLATES = Path(flow.__file__).parent / "templates"


def tabs(page: str) -> list[str]:
    nav = page[page.index('<nav class="tabs"'):]
    nav = nav[:nav.index("</nav>")]
    return re.findall(r'data-tab="(\w+)"', nav)


def test_dig_is_the_first_tab_and_each_tab_top_has_a_gear(crate):  # noqa: F811
    _app, c, _job, _recs = crate
    for url, tab in (("/", "dig"), ("/finds", "finds"), ("/review", "review"),
                     ("/visits", "visits")):
        page = c.get(url, headers=ALICE_H).text
        assert tabs(page) == ["dig", "finds", "review", "visits"], url
        assert f'data-tab="{tab}" aria-current="page"' in page or (
            f'data-tab="{tab}" class' in page), url
        assert 'class="gear" href="/settings"' in page, url
        assert ">Dig</a>" in page.replace("\n", "")
    assert "Alert settings" not in c.get("/", headers=ALICE_H).text


def test_the_new_names_reach_badges_and_alert_settings(crate):  # noqa: F811
    _app, c, _job, _recs = crate
    assert flow.badge({"quest": True}) == "WANTLIST"
    assert flow.badge({"mw_hot": True}) == "IN DEMAND"
    page = c.get("/settings", headers=ALICE_H).text
    for label in ("Gold and up", "Wantlist matches", "In demand", "Shiny pressings", "Essentials"):
        assert label in page, label
    assert "To review" in page and "Check these" not in page
    assert [k for k, _, _ in push.KINDS] == ["gold", "quest", "wanted", "shiny", "keeper"]


def test_no_old_names_left_in_templates():
    old = re.compile(r"WANT LIST|>WANTED<|Most wanted|Good listens?\b|Keepers|Check these|"
                     r">Correct<|>Incorrect<|Alert settings|Record tab|Record page")
    for p in TEMPLATES.glob("*.html"):
        assert not old.search(p.read_text()), p.name


def test_back_uses_history_and_tabs_keep_trails():
    js = (STATIC / "nav.js").read_text()
    assert "history.back()" in js and "cgTrail:" in js and "sessionStorage" in js
    assert set(W) >= {"dig", "value", "demand", "music", "essentials", "top", "foryou",
                      "right", "wrong", "hold", "to_review", "order"}


def test_the_visit_screen_has_one_list_with_views_and_a_crate_strip(crate):  # noqa: F811
    app, c, _job, _recs = crate
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    page = c.get(f"/visits/{vid}", headers=ALICE_H).text
    for b in ('data-by="value"', 'data-by="demand"', 'data-by="music"', 'data-by="order"',
              'data-music="essentials"', 'data-music="top"', 'data-music="gems"',
              'data-music="foryou"', 'id="crates"', 'data-crate="1"', 'class="menu"',
              "Crate page (old)", "Re-run"):
        assert b in page, b
    for gone in ("Sort:", ">Good listens<", "Review these records"):
        assert gone not in page, gone
    assert c.get(f"/visits/{vid}/list", headers=ALICE_H).status_code == 200


def test_old_urls_lead_to_their_views(crate):  # noqa: F811
    _app, c, _job, _recs = crate
    go = {"/finds?f=listen": "/finds?by=music&music=top",
          "/finds?f=keeper": "/finds?by=music&music=essentials",
          "/finds?f=wanted": "/finds?by=demand", "/finds?f=foryou": "/finds?by=music&music=foryou",
          "/finds?f=shiny": "/finds", "/finds?f=favorites": "/favorites"}
    for old, new in go.items():
        r = c.get(old, headers=ALICE_H, follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"] == new, old
    assert c.get("/favorites", headers=ALICE_H).status_code == 200
    assert 'href="/favorites"' in c.get("/finds", headers=ALICE_H).text


def test_menu_forms_return_to_the_visit(crate):  # noqa: F811
    from crategoblin.web.flow import back_to
    assert back_to("/visits/abc?crate=2", "/x") == "/visits/abc?crate=2"
    assert back_to("https://evil.example/", "/x") == "/x"
    assert back_to("/visits//evil", "/x") == "/x"


def test_a_record_opens_as_a_sheet_with_its_own_link(crate):  # noqa: F811
    app, c, job, recs = crate
    r = next(r for r in recs if not r.get("check"))
    t = f"{float(r['t']):.1f}"
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    page = c.get(f"/visits/{vid}", headers=ALICE_H).text
    assert f'data-sheet="/jobs/{job}/sheet?t={t}"' in page
    sheet = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H)
    assert sheet.status_code == 200 and "<html" not in sheet.text
    s = sheet.text
    for part in ("Find it", W["demand"], 'data-v="1"', 'data-v="-1"', 'data-v="2"',
                 W["right"], W["wrong"], W["hold"], W["more"], 'class="sh-fix" hidden'):
        assert part in s, part
    assert s.index("Find it") < s.index(W["demand"]) < s.index(W["more"])
    assert c.get(f"/jobs/{job}/sheet?t=99999.0", headers=ALICE_H).status_code == 404
    # a link to it (alerts): the sheet over its visit
    go = c.get(f"/r/{job}/{r['kind']}-{r['id']}?t={t}", headers=ALICE_H, follow_redirects=False)
    assert go.status_code == 303
    assert go.headers["location"].endswith(f"#rec={job}/{t}")
    assert go.headers["location"].split("#")[0] in ("/", f"/visits/{vid}")


def test_the_sheet_saves_the_same_verdicts_as_review(crate):  # noqa: F811
    _app, c, job, recs = crate
    r = next(r for r in recs if not r.get("check"))
    t = f"{float(r['t']):.1f}"
    for v in (1, -1, 2):
        assert c.post(f"/jobs/{job}/rate", content=f"rkey={t}&verdict={v}", headers={
            **ALICE_H, "Content-Type": "application/x-www-form-urlencoded"}).status_code == 200
        s = c.get(f"/jobs/{job}/sheet?t={t}", headers=ALICE_H).text
        assert f'data-v="{v}" aria-pressed="true"' in s, v
    js = (STATIC / "sheet.js").read_text()
    assert '"/jobs/" + sh.dataset.job + "/rate"' in js and "#rec=" in js


def test_deleted_visits_can_be_restored_from_visits(crate):  # noqa: F811
    app, c, _job, _recs = crate
    vid = app.state.store.db.execute("select id from visits").fetchone()[0]
    assert "Recently deleted" not in c.get("/visits", headers=ALICE_H).text
    c.post(f"/visits/{vid}/delete", headers=ALICE_H)
    assert "Recently deleted (1)" in c.get("/visits", headers=ALICE_H).text
    page = c.get("/visits/deleted", headers=ALICE_H).text
    assert f'action="/visits/{vid}/restore"' in page
    c.post(f"/visits/{vid}/restore", headers=ALICE_H)
    assert "Recently deleted" not in c.get("/visits", headers=ALICE_H).text
