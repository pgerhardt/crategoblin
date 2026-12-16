"""Where a record's claims can be checked (web/links.py), offline."""
from crategoblin.web import links

HALLMARK = {"kind": "master", "id": "752112", "title": "Symphony No.6", "artist": "Tchaikovsky",
            "value": 49.99, "price_for_sale": 1, "thin": True, "pressing_ids": ["8426515"],
            "pressing": "pressing identified from catalog number HLG-502",
            "source": "lowest asking price, pressing identified from catalog number HLG-502"}


def test_a_known_pressing_links_to_its_page_and_to_the_copies_its_price_is_from():
    """pmg, 2026-12-16: "It says one listed for $50 but I can't click that"."""
    assert links.page(HALLMARK) == ("https://www.discogs.com/release/8426515", "This pressing on Discogs")
    assert links.price(HALLMARK) == ("https://www.discogs.com/sell/release/8426515", "Price: the 1 copy for sale")


def test_an_album_whose_pressing_is_not_known_links_to_the_album():
    r = {**HALLMARK, "pressing_ids": [], "pressing": "", "price_for_sale": 73,
         "source": "lowest asking price over the 3 most-owned pressings"}
    assert links.page(r) == ("https://www.discogs.com/master/752112", "The album on Discogs")
    url, said = links.price(r)
    assert "master_id=752112" in url and said == "Price: cheapest of its common pressings"


def test_a_sales_based_price_says_so_and_no_price_has_no_line():
    r = {**HALLMARK, "sold_based": "VG"}
    assert links.price(r) == (
        "https://www.discogs.com/sell/release/8426515", "Price: Discogs' suggestion for VG. Copies for sale")
    assert links.price({**HALLMARK, "value": None}) == ("", "")


def test_the_owners_own_name_is_searched_and_no_name_has_no_link():
    r = {"kind": "read", "renamed": True, "title": "A B", "artist": "C", "value": None}
    assert links.page(r) == ("https://www.discogs.com/search/?q=C+A+B&type=all", "Search Discogs")
    assert links.page({"kind": "read", "title": "", "artist": ""}) == ("", "")


def test_an_open_pressing_question_links_each_pressing():
    r = {**HALLMARK, "check_pressing": True, "editions": [{"id": "1", "choice": "X 1"}, {"id": "2", "name": "reissue"}]}
    assert links.editions(r) == [("https://www.discogs.com/release/1", "X 1"),
                                 ("https://www.discogs.com/release/2", "reissue")]
    assert links.editions({**r, "check_pressing": False}) == []
