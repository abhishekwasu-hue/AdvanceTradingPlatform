"""TPL-SCR-2 Step 3: every card the Library lists names where its idea comes from (book, chapter, page - "page pending"
where the notes do not have it); the card payload carries them for the "Source" line in the card details."""
from app.strategy_templates import library


def test_every_listed_card_has_a_source():
    listed = [t for t in library.templates() if library.listed(t)]
    assert listed and all(t.sources for t in listed), [t.id for t in listed if not t.sources]
    for t in listed:
        for s in t.sources:
            assert s.book.strip() and (s.page is None or s.page.strip()), t.id


def test_the_card_payload_carries_the_sources():
    from app.strategy_templates.routes import _card
    t = library.get("K1")
    card = _card(t, True)
    assert card["sources"] and card["sources"][0]["book"] == t.sources[0].book
