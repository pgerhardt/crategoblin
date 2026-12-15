import gzip

from crategoblin.identify import artists

XML = b"""<artists>
<artist><id>35301</id><name>Paul McCartney</name><realname>James Paul McCartney</realname>
<aliases><name id="1210357">Bernard Webb</name></aliases></artist>
<artist><id>1210357</id><name>Bernard Webb</name><realname>James Paul McCartney</realname>
<namevariations><name>Webb</name></namevariations>
<aliases><name id="35301">Paul McCartney</name></aliases></artist>
<artist><id>82730</id><name>The Beatles</name>
<members><name id="35301">Paul McCartney</name></members></artist>
</artists>"""


def test_an_alias_credit_leads_to_the_famous_name_and_its_group(tmp_path):
    dump = tmp_path / "discogs_20261201_artists.xml.gz"
    dump.write_bytes(gzip.compress(XML))
    db = tmp_path / "artists.db"
    assert artists.build(db, dump, log=lambda s: None) == 3
    a = artists.Artists(db)
    assert [a.name(i) for i in a.aliases(1210357)] == ["Paul McCartney"]
    assert [a.name(i) for i in a.groups(35301)] == ["The Beatles"]
    assert a.groups(1210357) == []
