"""Notable pressings: foreign ones by each person's setting, and the three states of Shiny,
Misprint and Promo (pmg, 2026-12-15). Offline."""
import json

from PIL import Image

from crategoblin import config
from crategoblin.price import variants as measure
from crategoblin.web import variants
from crategoblin.web.verdicts import rkey


def option(rid, country, kind="", value=35.0):
    up = {"id": rid, "role": "up", "name": "1965 Chess", "label": "Chess", "catno": "CRL 4511",
          "country": country, "sold": value, "grade": "VG", "ask": 5.0, "choice": "Chess CRL 4511"}
    home = {"id": "2", "role": "common", "name": "1965 Cadet", "label": "Cadet", "country": "US",
            "catno": "LPS-757", "sold": 9.0, "grade": "VG", "ask": 3.0, "choice": "Cadet LPS-757"}
    return {"id": rid, "country": country, "kind": kind, "value": value, "year": 1965,
            "listed": 9, "note": "", "editions": [up, home], "tells": []}


def entry(*options, **kw):
    return {"10.0": {"id": "7", "settled": [], "options": list(options), **kw}}


def rec(**kw):
    return {"kind": "master", "id": "7", "t": 10.0, "title": "The In Crowd", "value": 2.0, **kw}


HAVE = {"rare_share": 0.1, "reissue_gap": 15}


def foreign(r, data, on=True, home="US", cfg=None, answers=None):
    return variants.foreign([r], data, rkey, on, home, cfg or {}, answers, "job")[0]


def test_a_foreign_pressing_flags_only_with_the_switch_and_says_where_it_is_from():
    uk = entry(option("1", "UK"))
    made = {"text": "CHESS | MADE IN ENGLAND"}
    r = foreign(rec(**made), uk)
    assert r["check_pressing"] and r["foreign"] == "UK"
    assert [e["name"] for e in r["editions"]] == ["UK pressing", "US pressing"]
    assert r["editions"][0]["choice"] == "UK: Chess CRL 4511"
    read = foreign(rec(), entry(option("1", "UK"), settled=["1"]))  # its number was read
    assert read["check_pressing"] and read["foreign"] == "UK"
    off = foreign(rec(**made), uk, on=False)
    assert not off["check_pressing"] and off["long_shots"] == ["1965 Chess UK CRL 4511"]
    home = foreign(rec(), uk, home="UK", on=False)  # at home in the UK it is no foreign copy
    assert home["check_pressing"] and "foreign" not in home


def test_a_foreign_pressing_nothing_points_to_is_a_long_shot_with_its_price():
    """The Who, See Me, Feel Me: "Turkey pressing $917 / US pressing $4" led the list."""
    r = foreign(rec(text="THE WHO | 732729 | Recorded in England",
                    long_shots=["1965 Chess UK CRL 4511", "1970 Polydor Italy 2121 010"]),
                entry(option("1", "UK", value=917.0)))
    assert not r["check_pressing"] and not r.get("editions") and not r.get("value_upside")
    assert r["long_shots"] == ["1970 Polydor Italy 2121 010",
                               "1965 Chess UK CRL 4511: $917 sold-based"]


def test_a_rare_variant_is_a_long_shot_but_an_original_beside_its_reissue_is_not():
    """Captain Fantastic: 2,000 signed copies on brown vinyl, against 20,748 ordinary ones."""
    def pair(have, year, common_year, catno="MCA 2142"):
        o = option("1", "US", value=760.0)
        up, home = o["editions"]
        up.update(have=have, year=year, catno=catno, label="MCA", name=f"{year} MCA")
        home.update(have=20748, year=common_year, catno="MCA-2142", label="MCA",
                    name=f"{common_year} MCA")
        return entry({**o, "note": "Brown", "year": year})
    r = foreign(rec(), pair(362, 1975, 1975), cfg=HAVE)
    assert not r["check_pressing"] and r["long_shots"] == [
        "1975 MCA US MCA 2142: $760 sold-based (Brown)"]
    assert foreign(rec(), pair(362, 1975, 2014, "X 1"), cfg=HAVE)["check_pressing"]
    assert foreign(rec(), pair(9000, 1975, 1975, "X 1"), cfg=HAVE)["check_pressing"]
    # as many owners, but nothing in the data tells the two apart: no question to ask
    assert not foreign(rec(), pair(9000, 1975, 1975), cfg=HAVE)["check_pressing"]


def test_what_the_video_or_the_owner_ruled_out_never_flags_and_an_old_flag_goes():
    old = rec(check_pressing=True, editions=[{"id": "1"}, {"id": "2"}], value_upside=35.0)
    r = foreign(dict(old), entry(option("1", "UK"), settled=["2"]))   # US number was read
    assert not r["check_pressing"] and not r.get("editions") and not r.get("long_shots")
    out = {"ruled_out": [{"job": "job", "t": 10.0, "releases": ["1"]}]}
    assert not foreign(dict(old), entry(option("1", "UK")), cfg=out)["check_pressing"]
    assert foreign(dict(old), entry(option("1", "UK")), cfg=out, answers={"10.0": "1"})[
        "check_pressing"]  # an answer names an edition: kept for upside.rule to apply
    assert foreign(dict(old), {})["check_pressing"]  # a run not measured yet stays as it was


def test_a_foreign_promo_never_flags_under_the_foreign_switch():
    assert not foreign(rec(), entry(option("1", "Greece", "promo")))["check_pressing"]


class Misprints:
    def why(self, r):
        return "Credits A. Smith" if "9" in (r.get("pressing_ids") or []) else ""

    def formats(self, rid):
        return {"1": "LP, Promo", "2": "LP, Album"}.get(rid, "")


class Shiny:
    def of_releases(self, ids):
        return "cut by Robert Ludwig" if ids == ["5"] else ""


def states(r, e=None):
    cfg = config.load()["variants"]
    n = variants.Notable(Misprints(), Shiny(), cfg)
    return {x["kind"]: x["state"] for x in n.annotate([r], {"10.0": e or {}}, rkey)[0]["variants"]}


def test_a_variant_is_flagged_when_known_possible_when_open_and_gone_when_ruled_out():
    pinned = "https://www.discogs.com/release/1"
    assert states(rec(fixed_url=pinned)) == {"promo": "flag"}
    assert states(rec(pressing_ids=["1"])) == {}    # the number is on the shop copy too
    assert states(rec(kind="release", id="1")) == {}                # the app's match alone
    assert states(rec(kind="release", id="5")) == {"shiny": "possible"}
    assert states(rec(pressing_ids=["9"])) == {"misprint": "flag"}
    assert states(rec(pressing_ids=["5"])) == {"shiny": "flag"}
    assert states(rec(pressing_ids=["2"], shiny=["x"])) == {}       # another pressing: not it
    assert states(rec(pressing_ids=["1", "2"])) == {}               # one of several: not known
    e = entry(option("1", "US", "promo"))["10.0"]
    assert states(rec(shiny=["x"]), e) == {"shiny": "possible", "promo": "possible"}
    assert states(rec(), {**e, "settled": ["2"]}) == {}             # the video rules it out
    assert states(rec(), {**e, "settled": ["1"], "kinds": {"1": "promo"}}) == {"promo": "flag"}
    assert states(rec(), {"id": "7", "promo_words": "not for sale"}) == {"promo": "flag"}
    assert states(rec(check=True, shiny=["x"]), e) == {}            # an unsure name


def test_a_misprint_nobody_pays_more_for_needs_words_on_what_to_look_for():
    said = {"id": "7", "stated": [{"id": "3", "kind": "misprint", "note": "A Smith",
                                   "label": "Capitol 5579"}]}
    assert states(rec(), said) == {"misprint": "possible"}
    assert states(rec(), {"id": "7", "kinds": {"3": "misprint"}}) == {}
    promo = {"id": "7", "stated": [{"id": "3", "kind": "promo", "note": "Promo", "label": "x"}]}
    assert states(rec(), promo) == {}                               # promos are common


def test_promo_wording_and_format_words():
    assert measure.promo_words("PROMOTIONAL COPY NOT FOR SALE") == "promotional copy"
    assert measure.promo_words("A Night Not To Forget") == ""
    kinds = config.load()["variants"]["kinds"]
    assert measure.kind_of("LP, Album, Promo, Mono", kinds) == "promo"
    assert measure.kind_of("LP, Album", kinds) == ""


def test_the_settings_page_saves_the_foreign_switch_and_home_country(tmp_path):
    import pytest
    pytest.importorskip("fastapi")
    from test_web import make
    _app, c = make(tmp_path)
    page = c.get("/settings").text
    assert 'name="foreign" value="1" checked' in page and "<option selected>US</option>" in page
    c.post("/settings", data={"what": "pressings", "home_country": "US"})
    page = c.get("/settings").text
    assert 'name="foreign" value="1">' in page and "<option selected>US</option>" in page
    assert 'name="gold" value="1" checked' in page  # the alert switches are untouched
    assert c.post("/settings", data={"what": "pressings", "home_country": "<x>"},
                  follow_redirects=False).status_code == 400


def test_runs_are_read_again_when_they_change(tmp_path):
    runs = variants.Runs()
    assert runs.of(tmp_path) == {}
    (tmp_path / "variants.json").write_text(json.dumps(entry()))
    assert "10.0" in runs.of(tmp_path)


def test_a_number_no_pressing_carries_is_not_shown_as_the_records_own():
    r = rec(title="Only You", catno="6", version_catnos=["F4163", "F4165", "7 PQ 2150"])
    looks = [{"t": 9.0, "vlm_read": {"title": "Only You", "catalog_number": "4165"}}]
    assert measure.number(r, looks) == {"catno": "F4165", "catno_read": ""}
    assert measure.number(r, []) == {"catno": "", "catno_read": ""}       # "6" says nothing
    far = [{**looks[0], "t": 30.0}]
    assert measure.number(r, far)["catno"] == ""                          # another record
    assert measure.number({**r, "catno": "F-4165"}, looks) == {}
    odd = measure.number({**r, "catno": "EPA-523"}, [])
    assert odd == {"catno": "", "catno_read": "EPA-523"}
    out = variants.numbers([dict(r)], {"10.0": {"id": "7", **odd}}, rkey)[0]
    assert (out["catno"], out["catno_read"]) == ("", "EPA-523")


def test_a_picture_disc_is_possible_when_seen_and_listed(tmp_path, monkeypatch):
    """Blondes Have More Fun, crate 3 at 2:28: the disc shows artwork, Discogs lists BSP 3276."""
    from crategoblin.identify import picdisc
    from crategoblin.price import rank

    for n, shade in (("a", 20), ("b", 200)):
        Image.new("L", (32, 32), shade).save(tmp_path / f"{n}.jpg")
    asked = []

    def model(messages, cfg):
        asked.append(1)
        return '{"disc": "picture", "colour": "", "sure": true}'

    recs = [rec(crop="a.jpg"), rec(crop="b.jpg", check=True), rec(crop="gone.jpg")]
    assert picdisc.ask(tmp_path, recs, {"model": "m"}, model) == {"a.jpg"} and len(asked) == 1

    def version(rid, fmt, country, have):
        return {"id": rid, "label": "Warner Bros. Records", "country": country, "catno": "BSP 3276",
                "format": fmt, "major_formats": ["Vinyl"], "released": "1978",
                "stats": {"community": {"in_collection": have, "in_wantlist": 1}}}

    listed = [version(1, "LP, Album", "US", 9000), version(2, "LP, Album, Picture Disc", "UK", 900),
              version(3, "LP, Album, Picture Disc", "US", 300)]
    monkeypatch.setattr(rank, "_versions", lambda client, mid: listed)
    disc = measure.picture(None, rec(), {"home_countries": ["US"]})
    assert disc == {"id": "3", "country": "US", "label": "Warner Bros. Records BSP 3276"}
    listed[1:] = []
    assert measure.picture(None, rec(), {"home_countries": ["US"]}) == {}

    class Quiet:
        def why(self, r): return ""
        def formats(self, rid): return ""
        def of_releases(self, ids): return ""

    def said(cfg, **kw):
        return variants.Notable(Quiet(), Quiet(), cfg).annotate(
            [rec(**kw)], entry(picture=disc), rkey)[0]["variants"]

    assert said({}) == []  # off
    got = said({"picture_disc": True})[0]
    assert got["label"] == "Possible Picture disc" and got["ref"] == "3"
    assert said({"picture_disc": True}, pressing_ids=["1"]) == []  # another pressing, known
    assert said({"picture_disc": True}, pressing_ids=["3"])[0]["label"] == "Picture disc"
