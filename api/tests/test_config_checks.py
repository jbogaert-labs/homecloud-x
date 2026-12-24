"""Instellingen die bij het starten nagekeken worden (bugaudit M7, L8, L9)."""

import pytest
from pydantic import ValidationError

from app.config import Settings


def make(tmp_path, **kw) -> Settings:
    return Settings(data_dir=tmp_path, jwt_secret="t" * 32, **kw)


def test_tijdzone_leeg_is_de_standaard_en_onbekend_stopt(tmp_path):
    assert make(tmp_path, timezone="").timezone == "Europe/Amsterdam"
    assert make(tmp_path, timezone="America/New_York").timezone == "America/New_York"
    with pytest.raises(ValidationError, match="PLATFORM_TIMEZONE"):
        make(tmp_path, timezone="Mars/Olympus")


def test_cluster_nodes_moeten_naam_is_ip_zijn(tmp_path):
    ok = make(tmp_path, cluster_nodes="node1=10.0.0.1, node2=10.0.0.2")
    assert ok.nodes() == [("node1", "10.0.0.1"), ("node2", "10.0.0.2")]
    with pytest.raises(ValidationError, match="PLATFORM_CLUSTER_NODES"):
        make(tmp_path, cluster_nodes="node1=10.0.0.1,node2")


def test_toegangstoken_minstens_twee_minuten(tmp_path):
    with pytest.raises(ValidationError):
        make(tmp_path, access_token_minutes=1)
    assert make(tmp_path, access_token_minutes=2).access_token_minutes == 2
