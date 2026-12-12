from crategoblin.identify import ocr


def test_sticker_track_is_not_the_album_title():
    def lines(*texts):
        return [{"text": t, "conf": 0.9} for t in texts]
    flowers = lines("d's", "st", "2", '"YOU DON', "ITCLUDESUES", "BRING ME", 'FLOWERS"',
                    "(A DUET WITH NEIL DIAMOND)", "GREATEST HIT", "HELEN REDD")
    assert ocr.sticker_track(flowers, "You Don't Bring Me Flowers")
    assert not ocr.sticker_track(flowers, "Barbra Streisand's Greatest Hits - Volume 2")
    # an album named after its hit, no "includes": the quoted title is the album's
    defranco = lines("FEATURING", "THE DeFRANCO FAMILY", '"SAVE THE', "TONY DeFRANO",
                     "LAST DANCE", 'FOR ME"')
    assert not ocr.sticker_track(defranco, "Save The Last Dance For Me")


def test_name_only_titles():
    from crategoblin.identify import catalog

    def c(artist, title):
        return catalog.Candidate("master", 1, artist, title, None, 0.0)
    assert ocr.name_only(c("Richard & Patti Roberts", "Richard & Patti"))
    assert ocr.name_only(c("Tempo", "Tempo"))
    assert not ocr.name_only(c("Richard Roberts, Patti Roberts", "Love Is..."))
    assert not ocr.name_only(c("Lenny Dee", "Lenny Dee In Hollywood"))
