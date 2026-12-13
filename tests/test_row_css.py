"""A record row's classes belong to record rows only (2026-12-13: the results page's
frame strip was class "find", and its grid and full-width image rules blew up every
`a.rec.find` row on the visit and Finds pages)."""
import re
from pathlib import Path

WEB = Path(__file__).parents[1] / "src/crategoblin/web"


def test_row_classes_are_only_used_by_record_rows():
    for t in sorted((WEB / "templates").glob("*.html")):
        for tag, classes in re.findall(r'<(\w+)[^>]*\bclass="([^"{]*)"', t.read_text()):
            used = set(classes.split()) & {"find"}
            assert not used or (tag == "a" and "rec" in classes.split()), (t.name, tag, classes)


def test_no_rule_sizes_images_inside_a_row_class_but_the_thumbnail():
    css = (WEB / "static/app.css").read_text()
    for sel, body in re.findall(r"([^{}]+)\{([^}]*)\}", css):
        for one in sel.split(","):
            parts = one.split()
            if (len(parts) >= 2 and parts[-1].startswith("img")
                    and parts[-1] != "img.th"
                    and set(re.findall(r"\.([\w-]+)", parts[0])) & {"find", "rec", "sum"}):
                assert "width" not in body and "grid" not in body, one.strip()
            if parts and parts[0] in (".find", ".rec", ".sum") and len(parts) == 1:
                assert "grid" not in body, one.strip()
