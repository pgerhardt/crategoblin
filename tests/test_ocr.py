from crategoblin.identify import catalog, ocr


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


def test_a_text_match_needs_a_word_of_the_artist():
    def line(t):
        return {"text": t, "conf": 0.9, "height": 40.0}

    def seen(lines, artist, title):
        c = catalog.Candidate("master", 1, artist, title, 1970, 0.0)
        return ocr.artist_seen([line(t) for t in lines], c)
    # IMG_5962 1:02 is Robbie Hiner; the catalog's only "The Old Time Gospel" is by others
    assert not seen(["SINGS", "THE OLD TIME GOSPEL"], "The Full Gospel Singers",
                    "The Old Time Gospel")
    assert seen(["iving", "rass", "A TASTE OF HONEY"], "Living Brass", "A Taste Of Honey")
    assert seen(["400YEARS", "Allrio Diaz"], "Alirio Díaz", "400 Years Of The Classical Guitar")
    assert seen(["DISCO DYNAMITE"], "Various", "Disco Dynamite")
