from crategoblin.identify.merge import identity, merge_adjacent


def e(t, mid=None, title=None):
    d = {"t": t}
    if mid:
        d["master_id"] = mid
    if title:
        d.update(artist="A", title=title)
    return d


def test_identity():
    assert identity(e(1, "7")) == "m7"
    assert identity(e(1, title="Mr. Piano")) == "ta mr piano"
    assert identity(e(1)) is None


def test_merges_neighbours_naming_the_same_record():
    out = merge_adjacent([e(1, "7"), e(2, "7"), e(3, "8"), e(4, "7")])
    assert [x["t"] for x in out] == [2, 3, 4]  # 4 is the same as 1 but not adjacent
    assert out[0]["merged_t"] == [2] and out[0]["t_first"] == 1


def test_unnamed_between_same_record_is_absorbed():
    out = merge_adjacent([e(1, "7"), e(2), e(3, "7"), e(4)])
    assert [x["t"] for x in out] == [2, 4]  # timed at the middle of 1, 2, 3
    assert out[0]["merged_t"] == [2, 3]
    kept = merge_adjacent([e(1, "7"), e(2), e(3, "7")], absorb_unnamed=False)
    assert [x["t"] for x in kept] == [1, 2, 3]


def test_far_apart_is_not_merged():
    assert len(merge_adjacent([e(1, "7"), e(9, "7")], max_gap=3)) == 2


def test_merge_keeps_entries_sorted_by_time():
    out = merge_adjacent([e(3, "8"), e(1, "7"), e(2, "7")])
    assert [x.get("master_id") for x in out] == ["7", "8"]
