import pytest

from app.rating.zones import Zone, classify_postcode


@pytest.mark.parametrize(
    ("postcode", "country", "zone"),
    [
        ("75001", "FR", Zone.MAINLAND),
        ("13001", "FR", Zone.MAINLAND),
        ("01000", "FR", Zone.MAINLAND),
        ("19000", "FR", Zone.MAINLAND),  # just before Corsica
        ("21000", "FR", Zone.MAINLAND),  # just after Corsica
        ("20000", "FR", Zone.CORSICA),  # Ajaccio (2A)
        ("20200", "FR", Zone.CORSICA),  # Bastia (2B)
        ("20620", "FR", Zone.CORSICA),
        ("97100", "FR", Zone.OVERSEAS),  # Guadeloupe
        ("97200", "FR", Zone.OVERSEAS),  # Martinique
        ("97300", "FR", Zone.OVERSEAS),  # Guyane
        ("97400", "FR", Zone.OVERSEAS),  # La Reunion
        ("97500", "FR", Zone.OVERSEAS),  # Saint-Pierre-et-Miquelon
        ("97600", "FR", Zone.OVERSEAS),  # Mayotte
        ("97700", "FR", Zone.UNSUPPORTED),  # Saint-Barthelemy, outside 971-976
        ("98800", "FR", Zone.UNSUPPORTED),  # Nouvelle-Caledonie
        ("98000", "FR", Zone.MAINLAND),  # Monaco
        (" 75 001 ", "FR", Zone.MAINLAND),
        ("7500", "FR", Zone.UNSUPPORTED),
        ("75A01", "FR", Zone.UNSUPPORTED),
        ("00100", "FR", Zone.UNSUPPORTED),
        ("10115", "DE", Zone.UNSUPPORTED),
        ("75001", "fr", Zone.MAINLAND),
    ],
)
def test_classify_postcode(postcode, country, zone):
    assert classify_postcode(postcode, country) is zone
