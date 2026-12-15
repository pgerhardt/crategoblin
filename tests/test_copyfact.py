"""Quiet facts about one copy (web/copyfact.py), from config and from a file kept out of git."""
import json

from crategoblin.web import copyfact


def test_facts_join_and_names_come_from_the_data_folder(tmp_path):
    (tmp_path / "f.json").write_text(json.dumps([{"job": "j", "t": 12.3, "label": "Owner sticker", "text": "A B"}]))
    cfg = {"copy_facts": {"private": "f.json", "rulings": [
        {"job": "j", "t": 12.3, "label": "Sound-alike", "text": "studio singers"}]}}
    recs = [{"t": 12.3}, {"t": 5.0}]
    copyfact.annotate("j", recs, copyfact.load(cfg, tmp_path), "")
    assert recs[0]["copy_fact"] == "Sound-alike: studio singers. Owner sticker: A B"
    assert not recs[1].get("copy_fact")
    (tmp_path / "f.json").write_text("not json")            # a broken file takes nothing else down
    assert len(copyfact.load(cfg, tmp_path)["rulings"]) == 1
