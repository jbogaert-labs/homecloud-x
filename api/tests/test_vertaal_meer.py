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
    ],
)
def test_bekende_teksten_in_het_engels(dutch: str, english: str) -> None:
    assert vertaal.english(dutch) == english


def test_onbekend_blijft_staan() -> None:
    assert vertaal.english("connection reset by peer") == "connection reset by peer"
