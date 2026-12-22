"""db-copy zonder PostgreSQL: hoe een rij van SQLite klaargemaakt wordt."""


def test_rij_klaar_voor_postgresql():
    """Bugaudit M8 en L6: een tijd zonder zone uit SQLite is UTC (niet de lokale tijd van de
    omgeving), en een NUL-teken gaat uit tekst."""
    from datetime import UTC, datetime

    from app.dbcopy import _aware_columns, _fix_row
    from app.models import Job

    aware = _aware_columns(list(Job.__table__.columns))
    assert "created_at" in aware and "type" not in aware
    row = _fix_row({"created_at": datetime(2026, 12, 1, 12), "type": "a\x00b"}, aware)
    assert row == {"created_at": datetime(2026, 12, 1, 12, tzinfo=UTC), "type": "ab"}
