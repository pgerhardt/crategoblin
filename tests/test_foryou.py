"""For you: Good listen lifted by the person's own collection, offline."""
import json
from pathlib import Path

from crategoblin.price import foryou

FIX = json.loads((Path(__file__).parent / "fixtures" / "discogs_collection.json").read_text())
PROF = foryou.Profile.build(FIX["releases"], FIX["wants"])
INFO = {
    "m1": {"artists": [{"name": "Mantovani"}], "labels": [{"name": "London Records"}],
           "styles": ["Easy Listening"], "genres": ["Pop"], "year": 1960},
    "m2": {"artists": [{"name": "Lee Morgan"}], "labels": [{"name": "Blue Note"}],
           "styles": ["Hard Bop"], "genres": ["Jazz"], "year": 1964},
    "m3": {"artists": [{"name": "Polka Band"}], "labels": [{"name": "Polka Co"}],
           "styles": ["Polka"], "genres": ["Folk"], "year": 1975},
}


def rec(key, gl, **kw):
    return {"kind": "master", "id": key, "artist": "x", "title": key, "good_listen": gl, **kw}


def test_same_artist_lifts_most_then_label_and_style_and_unrelated_not_at_all():
    recs = [rec("m3", 4.4), rec("m2", 4.0), rec("m1", 3.9)]
    foryou.annotate(recs, PROF, lambda r: INFO[r["id"]])
    got = {r["id"]: r for r in recs}
    assert got["m3"]["for_you"] == 4.4 and got["m3"]["for_you_why"] == ""
    assert got["m1"]["for_you"] > got["m2"]["for_you"] > 4.0
    assert got["m1"]["for_you_why"] == "Your records: 2 by Mantovani"
    assert got["m2"]["for_you_why"] == "Your records: 1 on Blue Note"
    order = sorted(recs, key=lambda r: -r["for_you"])
    assert [r["id"] for r in order] == ["m1", "m3", "m2"]   # an unrelated 4.4 still beats 4.0


def test_without_release_details_the_artist_is_matched_by_name():
    r = rec("zz", 3.8, artist="Mantovani And His Orchestra")
    foryou.annotate([r], PROF, lambda r: {})
    assert r["for_you"] > 3.8 and "Mantovani" in r["for_you_why"]
    r = rec("zz", 3.8, artist="Mantovanis")          # whole words only
    foryou.annotate([r], PROF, lambda r: {})
    assert r["for_you"] == 3.8


def test_owned_records_are_marked_and_are_no_pick():
    owned = rec("9002", 4.9)
    pressing = {"kind": "release", "id": "555", "good_listen": 4.9, "artist": "x",
                "master_of": "9003"}
    unsure = rec("m1", 4.9, check=True)
    foryou.annotate([owned, pressing, unsure], PROF, lambda r: INFO.get(r["id"], {}))
    assert owned["own_this"] and owned["for_you"] is None
    assert pressing["own_this"] and pressing["for_you"] is None
    assert unsure["for_you"] is None and not unsure.get("own_this")


def test_no_profile_no_for_you_and_weights_come_from_config():
    r = rec("m1", 3.9)
    foryou.annotate([r], None, lambda r: INFO[r["id"]])
    assert "for_you" not in r
    foryou.annotate([r], PROF, lambda r: INFO[r["id"]], {"artist": 0, "label": 0, "style": 0,
                                                          "genre": 0, "decade": 0})
    assert r["for_you"] == 3.9


class FakeClient:
    token = "t"

    def __init__(self):
        self.paths = []

    def identity_username(self):
        return "box_user"

    def get(self, path, params=None, max_age_days=None):
        self.paths.append(path)
        if "/collection/" in path:
            return {"releases": FIX["releases"], "pagination": {"pages": 1}}
        if path.endswith("/wants"):
            return {"wants": [], "pagination": {"pages": 1}}
        return INFO.get(path.rsplit("/", 1)[-1], {})


def test_web_for_you_is_the_box_persons_only(tmp_path):
    from fastapi.testclient import TestClient

    from crategoblin.web.foryou import ForYou
    from test_accounts import ALICE, BOB, app_for

    src = ForYou({"discogs": {}}, tmp_path, lambda: "alice@example.com",
                 client=FakeClient(), cache_only=FakeClient())
    app = app_for(tmp_path, foryou_src=src)
    c = TestClient(app, base_url="http://127.0.0.1:8790")
    assert src.profile("alice@example.com").records == 3
    assert src.profile("bob@example.com") is None
    assert "For you" in c.get("/finds", headers=ALICE).text
    page = c.get("/finds?by=music&music=foryou", headers=BOB).text
    assert 'data-foryou="0"' in page and "needs your Discogs linked" in page
