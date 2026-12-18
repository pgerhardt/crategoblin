"""Steely Dan's Gold (CSNY crate 2:08, pmg 2026-12-18): its $20 note was read on a still that
lies between the record's two views, and its plant read as "EUROPEAN" (Europadisk Press)."""
from crategoblin.identify import storenote
from crategoblin.price import pressing


def test_a_price_between_two_views_of_one_record_is_its():
    found = {"crop_0115_0127.4s.jpg": {"price": None, "notes": []},
             "crop_0118_0130.6s.jpg": {"price": 20.0, "notes": [], "box": [0, 0, 1, 1]},
             "crop_0119_0132.0s.jpg": {"price": None, "notes": []},
             "crop_0120_0140.0s.jpg": {"price": 9.0, "notes": [], "box": [0, 0, 1, 1]}}
    preds = [{"t": 127.4, "t_end": 127.6, "crop": "crop_0115_0127.4s.jpg", "master_id": 65841,
              "artist": "Steely Dan", "title": "Gold"},
             {"t": 132.0, "t_start": 131.1, "crop": "crop_0119_0132.0s.jpg", "master_id": 65841,
              "artist": "Steely Dan", "title": "Gold"},
             {"t": 141.0, "crop": "x.jpg", "master_id": 1, "artist": "B", "title": "C"}]
    storenote.stamp(preds, found)
    assert "crop_0118_0130.6s.jpg" in preds[0]["store"]
    assert "crop_0120_0140.0s.jpg" not in preds[1]["store"]  # between two records: no one's
    got = storenote.settle(found, list(preds[0]["store"]), "Gold", "Steely Dan")
    assert got["store_price"] == 20.0


def test_a_plant_is_spelled_as_the_text_reader_saw_it():
    notes = [{"note": "European pressing", "sure": False, "plant": "EUROPEAN"}]
    storenote.respell(notes, "MCA-37243 | STEELY DAN | EUROPADISK | PRESS")
    assert notes[0]["plant"] == "EUROPADISK" and notes[0]["note"] == "Europadisk pressing"
    same = [{"note": "Pinckneyville pressing", "sure": False, "plant": "PINCKNEYVILLE"}]
    assert storenote.respell(same, "PINCKNEYVILLE PRESSING")[0]["plant"] == "PINCKNEYVILLE"


def test_a_release_that_says_press_names_its_plant():
    class Local:
        def release(self, rid):
            return {"formats": [{"text": "Europadisk Press"}]}

    class C:
        local = Local()
    q = pressing.Pressing(id="4652305", label="MCA", catno="MCA-37243", year=1984, country="US",
                          fmt="LP", have=0, want=0, ask=None, for_sale=None, trusted=False,
                          sold=None)
    assert pressing.named_plant(C(), q) == "Europadisk"
