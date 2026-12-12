from crategoblin import config


def test_overlay_replaces_values_table_by_table(tmp_path, monkeypatch):
    over = tmp_path / "over.toml"
    over.write_text('[vlm]\nanswer_cache = "/tmp/x"\n')
    monkeypatch.setenv("CG_CONFIG_OVERLAY", str(over))
    cfg = config.load()
    assert cfg["vlm"]["answer_cache"] == "/tmp/x"
    assert cfg["vlm"]["model"]  # the rest of the table is kept
