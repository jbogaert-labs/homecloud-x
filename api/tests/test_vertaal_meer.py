"""Stored Dutch texts of FitTrackee imports and sync folders read in English (app/vertaal.py)."""

import pytest

from app import vertaal


@pytest.mark.parametrize(
    ("dutch", "english"),
    [
        ("FitTrackee is niet bereikbaar", "FitTrackee cannot be reached"),
        ("FitTrackee gaf HTTP 503", "FitTrackee returned HTTP 503"),
        ("FitTrackee gaf HTTP 401 bij het aanmelden", "FitTrackee returned HTTP 401 on sign-in"),
        ("geen FitTrackee op dit adres (geen JSON)", "no FitTrackee at this address (no JSON)"),
        ("12: niet gevonden", "12: not found"),
        ("Ochtendloop: foto a.jpg niet gevonden", "Ochtendloop: photo a.jpg not found"),
        ("De map in Bestanden is weg", "The folder in Files is gone"),
        (
            "De map in Bestanden is weg of ligt in de prullenbak",
            "The folder in Files is gone or in the trash",
        ),
        (
            "Botst met Foto.jpg (alleen hoofdletters anders)",
            "Clashes with Foto.jpg (differs only in letter case)",
        ),
        (
            "Botst met 'map /a.txt' (alleen spaties rond de naam anders)",
            "Clashes with 'map /a.txt' (differs only in spaces around the name)",
        ),
        (
            "Map is elders verwijderd, maar bevat hier genegeerde bestanden; zet (?d) voor het "
            "patroon om ze mee te verwijderen",
            "Folder was deleted elsewhere, but holds ignored files here; put (?d) in front of the "
            "pattern to delete them along with it",
        ),
        (
            "Te weinig vrije ruimte op de schijf van het platform",
            "Not enough free space on the disk of the platform",
        ),
        (
            "Nieuw in het platform; eerst opnieuw scannen",
            "New on the platform; scanning again first",
        ),
        (
            "Ophalen mislukt: blok 3 niet goed ontvangen",
            "Fetching failed: block 3 was not received correctly",
        ),
    ],
)
def test_bekende_teksten_in_het_engels(dutch: str, english: str) -> None:
    assert vertaal.english(dutch) == english


def test_onbekend_blijft_staan() -> None:
    assert vertaal.english("connection reset by peer") == "connection reset by peer"


def test_standaardnamen_in_de_taal_van_het_verzoek() -> None:
    from datetime import datetime

    from app.sport import track

    morning = datetime(2026, 12, 22, 8, 0)
    assert track.default_name("run", morning) == "Ochtendloop"
    token = vertaal.ENGLISH.set(True)
    try:
        assert track.default_name("run", morning) == "Morning run"
        assert track.default_name("hike", None) == "Hike"
        assert vertaal.pick("Taken", "Tasks") == "Tasks"
    finally:
        vertaal.ENGLISH.reset(token)
    assert vertaal.pick("Taken", "Tasks") == "Taken"
