"""scripts/rollout.py: the switches it turns, and a way back that keeps the answers."""
import importlib.util
import json
import sqlite3
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rollout", ROOT / "scripts" / "rollout.py")
rollout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rollout)


def off(text):
    """config.toml with every switch of the rollout off, whatever it is today."""
    for table, key in rollout.SWITCHES.values():
        head, rest = text.split(f"\n[{table}]", 1)
        text = head + f"\n[{table}]" + rest.replace(f"{key} = true", f"{key} = false", 1)
    return text


def test_each_yes_turns_its_own_switch_and_no_other():
    was = off((ROOT / "config.toml").read_text())
    old = tomllib.loads(was)

    def at(cfg, q):
        table, key = rollout.SWITCHES[q]
        for part in table.split("."):
            cfg = cfg[part]
        return cfg[key]

    for q in rollout.SWITCHES:
        new = tomllib.loads(rollout.switch(was, {q, 4, 10}))
        assert [at(new, x) for x in rollout.SWITCHES] == [x == q for x in rollout.SWITCHES]
        assert at(old, q) is False
    both = tomllib.loads(rollout.switch(was, {1, 3}))
    assert both["singles"]["cover_check"]["enabled"] is False  # 45s stay out of the cover check
    assert both["label_check"]["enabled"] is False             # and LPs out of the label check


def test_undo_puts_the_lists_back_and_leaves_the_answers(tmp_path, capsys):
    web = tmp_path / "web"
    run = web / "jobs" / "j1" / "run"
    run.mkdir(parents=True)
    con = sqlite3.connect(web / "jobs.db")
    con.execute("create table jobs (id, kind, status, deleted_at, rerun, same_as, created)")
    con.execute("insert into jobs values ('j1', 'lp', 'done', null, '', '', 1)")
    for t in ("ratings", "marks", "bought"):
        con.execute(f"create table {t} (job, rkey, at)")
    con.commit()
    (run / "ranked.json").write_text(json.dumps([{"title": "before"}]))
    kept = rollout.backup(web, tmp_path / "backups")
    (run / "ranked.json").write_text(json.dumps([{"title": "after"}]))
    (run / "dividers.json").write_text("{}")
    con.execute("insert into ratings values ('j1', '3.0', 9)")
    con.commit()
    rollout.undo(web, kept)
    assert json.loads((run / "ranked.json").read_text()) == [{"title": "before"}]
    assert not (run / "dividers.json").exists()
    assert con.execute("select count(*) from ratings").fetchone() == (1,)
    assert "answered since the change: j1 at 3.0" in capsys.readouterr().out


def test_a_renamed_row_never_joins_the_album_its_owner_rejected():
    """IMG_5959 0:43: "a Cadence Records disc" was left out once Soft Lights was sure."""
    from crategoblin.web.flow import listed_as

    box = {"kind": "master", "id": 3870469}
    assert listed_as(box) == ("master", "3870469")
    assert listed_as({**box, "renamed": True}) == ("read", "")  # stands alone, like an unread one
    assert listed_as({**box, "renamed": True, "fixed_release": 5, "fixed_master": 7}) == (
        "master", "7")
    assert listed_as({**box, "renamed": True, "fixed_release": 5}) == ("release", "5")
