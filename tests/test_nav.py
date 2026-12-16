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
    for label in ("Gold and up", "Wantlist matches", "Check pressing", "In demand", "Shiny pressings",
                  "Essentials"):
        assert label in page, label
    assert "To review" in page and "Check these" not in page
    assert [k for k, _, _ in push.KINDS] == ["gold", "quest", "pressing", "wanted", "shiny", "misprint",
                                            "promo", "keeper"]


def test_no_old_names_left_in_templates():
    old = re.compile(r"WANT LIST|>WANTED<|Most wanted|Good listens?\b|Keepers|Check these|"
                     r">Correct<|>Incorrect<|Alert settings|Record tab|Record page")
    for p in TEMPLATES.glob("*.html"):
        assert not old.search(p.read_text()), p.name


def test_back_uses_history_and_tabs_keep_trails():
    js = (STATIC / "nav.js").read_text()
    assert "history.back()" in js and "cgTrail:" in js and "sessionStorage" in js
    # Visits and Review open at their start, never on the page left open there
    assert 'tab !== "visits" && tab !== "review" && ssGet("cgTrail:"' in js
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


def test_the_discogs_link_goes_to_the_pressing_when_known():
    from types import SimpleNamespace

    from crategoblin.web.app import discogs_url
    s45, lp = SimpleNamespace(kind="45"), SimpleNamespace(kind="")
    assert discogs_url({"kind": "release", "id": 7}, lp) == "https://www.discogs.com/sell/release/7"
    assert discogs_url({"kind": "master", "id": 5, "pressing_ids": ["9"]}, s45) == \
        "https://www.discogs.com/sell/release/9"
    assert discogs_url({"kind": "master", "id": 5, "fixed_url":
                        "https://www.discogs.com/release/3"}, s45).endswith("/sell/release/3")
    assert discogs_url({"kind": "master", "id": 5, "pressing_ids": ["9", "8"],
                        "pressing": "pressing identified from catalog number X-1"}, s45) == \
        "https://www.discogs.com/sell/release/9"
    assert "master_id=5" in discogs_url({"kind": "master", "id": 5, "pressing_ids": ["9", "8"],
                                         "pressing": "pressing identified from label Decca"}, s45)
    u = discogs_url({"kind": "master", "id": 501851}, s45)
    assert "sell/list?master_id=501851" in u and "format_desc=7%22" in u
    assert "format_desc=LP" in discogs_url({"kind": "master", "id": 5}, lp)


def test_a_catalog_number_two_labels_share_is_settled_by_the_label_named():
    from crategoblin.price import pressing as pr
    mk = lambda i, label, have: pr.Pressing(str(i), label, "D-2425", None, "US", '7"', have, 1)
    ps = [mk(3732960, "MCA Records", 50), mk(6683806, "Goldies 45", 10), mk(5, "Roulette", 90)]
    ps[2].catno = "GG-128"
    text = 'goldies | Almino Music | "PRETTY BLUE EYES" | STEVE LAWRENCE | D-2425'
    found, how = pr.identify(ps, [], text, {"catno_ratio": 80})
    assert [p.id for p in found] == ["6683806"] and how.startswith("catalog number")


def test_visits_first_puts_the_visits_list_at_the_door_and_dig_one_tap_away(tmp_path):
    from fastapi.testclient import TestClient

    import test_player as tp
    real = tp.create_app

    def visits_home(cfg, *a, **k):
        cfg["web"]["home"] = "visits"
        return real(cfg, *a, **k)
    tp.create_app = visits_home
    try:
        app = tp.app_with_apple(tmp_path, [])
    finally:
        tp.create_app = real
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    first = c.get("/", headers=ALICE_H).text
    assert f"<h1>{W['visits']}</h1>" in first and 'data-tab="visits"' in first
    tabs = re.findall(r'data-tab="(\w+)"', first.split('<nav class="tabs"')[1].split("</nav>")[0])
    assert tabs == ["visits", "finds", "review", "dig"]
    assert 'href="/dig" class="dig-tab"' in first and W["start_visit"] in first
    assert 'data-tab="dig"' in c.get("/dig", headers=ALICE_H).text      # Dig, at /dig
    go = c.post("/visits", content="name=Hillcrest", follow_redirects=False, headers={
        **ALICE_H, "Content-Type": "application/x-www-form-urlencoded"})
    assert go.headers["location"] == "/dig"                              # straight to record
    first = c.get("/", headers=ALICE_H).text
    assert "Hillcrest" in first and W["record_crate"] in first and W["live_now"] in first
    assert c.get("/visits", headers=ALICE_H).status_code == 200          # old links work


def test_reviews_buttons_leave_no_room_for_a_tab_bar_the_app_hides():
    css, js = (STATIC / "app.css").read_text(), (STATIC / "nav.js").read_text()
    assert 'if (inApp) document.documentElement.style.setProperty("--tabs", "0px")' in js
    assert ".rv > .rv-btns { position: sticky; bottom: calc(var(--tabs, 61px)" in css
    assert "bottom: calc(61px" not in css and "bottom: calc(142px" not in css
