"""Unsure names in the lists: kept where their claimed price puts them, marked unsure,
never a confirmed gem; Top rated in Finds has a bar (offline)."""
import json

import pytest

pytest.importorskip("fastapi")
from test_player import ALICE_H, crate  # noqa: F401  (fixture)


def test_an_unsure_name_is_listed_marked_and_never_a_gem(crate):  # noqa: F811
    app, c, job, _ = crate
    f = app.state.store.run_dir(job) / "ranked.json"
    rows = json.loads(f.read_text())
    a, b = rows[0], rows[1]
    a.update(check=True, value=60.0, tier="mythic", gem=True, gem_score=9.0, gem_why="odd",
             title="Odd Match", flip=False, check_pressing=False)
    b.update(check=False, value=12.0, tier="gold", good_listen=4.6, title="Sure Thing",
             pressing_ids=["5514169"], suggested={"5514169": {"NM": 20.1, "VG+": 15.38}})
    f.write_text(json.dumps(rows))
    finds = c.get("/finds", headers=ALICE_H).text
    at = finds.index('<span class="title">Odd Match')
    row = finds[finds.rindex("<a ", 0, at):finds.index("</a>", at)]
    assert "unsure match" in row and ">UNSURE<" in row and 'data-gem="-9"' in row
    assert "◆" not in row and 'data-bar="v' in row             # above the bar on its price
    assert finds.index('<span class="title">Odd Match') < finds.index('<span class="title">Sure Thing')
    top = finds[finds.rindex("<a ", 0, finds.index('<span class="title">Sure Thing')):]
    assert 't"' in top.split("data-bar=")[1][:8]                # 4.6 clears Top rated
    sheet = c.get(f"/jobs/{job}/sheet?t={float(a['t']):.1f}", headers=ALICE_H).text
    assert "To review: unsure match" in sheet
    sheet = c.get(f"/jobs/{job}/sheet?t={float(b['t']):.1f}", headers=ALICE_H).text
    assert "Discogs suggests" in sheet and "this pressing: VG+ $15 · NM $20" in sheet
