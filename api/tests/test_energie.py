"""Plugin energie (app/energie, routers/energie.py): the picture of now from a fake Home
Assistant. What counts is what the API gives when a value is missing, old or wrong: never an old
number as the current one."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from sqlalchemy import select

from app.energie import ha, instellingen, nu
from app.main import app
from app.models import Setting
from app.plugins import catalog, runtime
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/energie"
PLUGIN = "/api/v1/admin/plugins/energie"
TOKEN = "long-lived-token-for-tests"
SENSORS = {
    "afname_vermogen": "sensor.p1_power_consumption",
    "injectie_vermogen": "sensor.p1_power_production",
    "zon_vermogen": "sensor.inverter_input_power",
}


class FakeHa:
    """A Home Assistant with a few sensors. Every request it gets is kept in `calls`. Like the
    real one over REST, it only tells when a value last changed: `age_s` in `put`."""

    def __init__(self) -> None:
        self.now = datetime.now(UTC).replace(microsecond=0)
        self.calls: list[tuple[str, str]] = []
        self.down = False
        self.status = 200
        self.with_reported = True
        self.states: dict[str, dict] = {}
        self.put("sensor.p1_power_consumption", "0.000", "kW", "P1 afname")
        self.put("sensor.p1_power_production", "2.140", "kW", "P1 injectie")
        self.put("sensor.inverter_input_power", "3200", "W", "Huawei omvormer")
        self.put("sensor.p1_energy_import", "12345.678", "kWh", "P1 teller afname", "energy")
        self.put("sensor.living_temperature", "20.5", "°C", "Woonkamer", "temperature")

    def put(self, entity_id, state, unit, name, device_class="power", age_s=2.0):
        at = (self.now - timedelta(seconds=age_s)).isoformat()
        self.states[entity_id] = {
            "entity_id": entity_id,
            "state": state,
            "attributes": {
                "unit_of_measurement": unit,
                "friendly_name": name,
                "device_class": device_class,
                "state_class": "measurement",
            },
            "last_changed": at,
            "last_updated": at,
            "last_reported": at,
        }

    def _state(self, entity_id: str) -> dict:
        s = dict(self.states[entity_id])
        if not self.with_reported:
            s.pop("last_reported")
        return s

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        if self.down:
            raise httpx.ConnectError("no route to host")
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, text="401: Unauthorized")
        if self.status != 200:
            return httpx.Response(self.status, text="boom")
        headers = {"Date": format_datetime(self.now, usegmt=True)}
        path = request.url.path
        if path == "/api/states":
            return httpx.Response(200, json=[self._state(e) for e in self.states], headers=headers)
        entity_id = path.removeprefix("/api/states/")
        if path.startswith("/api/states/") and entity_id in self.states:
            return httpx.Response(200, json=self._state(entity_id), headers=headers)
        return httpx.Response(404, json={"message": "Entity not found."}, headers=headers)


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def fake(monkeypatch):
    f = FakeHa()
    monkeypatch.setattr(ha, "_transport", httpx.MockTransport(f))
    nu.forget()
    yield f
    nu.forget()


async def turn_on(client, headers, sensors=SENSORS, **config):
    assert (await client.post(f"{PLUGIN}/enable", headers=headers)).status_code == 200
    r = await client.put(
        f"{PLUGIN}/options",
        json={"values": {"ha_url": "http://ha.lan:8123/", "ha_token": TOKEN}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    r = await client.put(
        f"{API}/instellingen", json={"sensoren": sensors, **config}, headers=headers
    )
    assert r.status_code == 200, r.text
    return r.json()


async def now(client, headers) -> dict:
    nu.forget()
    r = await client.get(f"{API}/nu", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_manifest():
    p = catalog.by_id()["energie"]
    assert p.builtin and p.off_by_default and not p.old_default_on and not p.default_on
    assert (p.menu, p.subgroup) == ("thuis", "huishouden")
    assert p.migrations == () and p.permissions == ("netwerk",)
    assert {o.key: o.kind for o in p.options} == {"ha_url": "url", "ha_token": "secret"}
    assert next(o for o in p.options if o.key == "ha_token").goes_to == ("ha_url",)


async def test_uit_tot_een_beheerder_hem_aanzet(client, admin, rt, fake):
    headers, _ = admin
    r = await client.get(f"{API}/nu", headers=headers)
    assert r.status_code == 404
    assert (await client.post(f"{PLUGIN}/enable", headers=headers)).status_code == 200
    body = await now(client, headers)
    assert body["status"] == "niet_ingesteld" and body["huis_w"] is None
    assert fake.calls == []
    r = await client.get(f"{API}/sensoren", headers=headers)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "energie_geen_ha"
    await client.put(
        f"{PLUGIN}/options",
        json={"values": {"ha_url": "http://ha.lan:8123", "ha_token": TOKEN}},
        headers=headers,
    )
    assert (await now(client, headers))["status"] == "geen_sensoren"
    assert fake.calls == []


async def test_token_is_een_geheim(client, admin, rt, fake, settings):
    headers, _ = admin
    await turn_on(client, headers)
    async with maker(settings)() as session:
        rows = (await session.scalars(select(Setting))).all()
    stored = {row.key: str(row.value) for row in rows}
    assert not any(TOKEN in value for value in stored.values())
    assert "http://ha.lan:8123" in stored["plugins"]
    listing = (await client.get("/api/v1/admin/plugins", headers=headers)).text
    assert TOKEN not in listing
    for path in ("nu", "instellingen", "sensoren"):
        assert TOKEN not in (await client.get(f"{API}/{path}", headers=headers)).text
    # Another address: the token does not travel along by itself
    r = await client.put(
        f"{PLUGIN}/options", json={"values": {"ha_url": "http://elders:8123"}}, headers=headers
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "secret_again"


async def test_sensoren_kiezen_met_waarde_en_eenheid(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers, sensors={})
    body = (await client.get(f"{API}/sensoren", headers=headers)).json()
    items = {i["entity_id"]: i for i in body["items"]}
    assert "sensor.living_temperature" not in items
    assert items["sensor.inverter_input_power"] == {
        "entity_id": "sensor.inverter_input_power",
        "name": "Huawei omvormer",
        "kind": "vermogen",
        "state": "3200",
        "value": 3200.0,
        "unit": "W",
        "device_class": "power",
        "state_class": "measurement",
        "at": (fake.now - timedelta(seconds=2)).isoformat(),
        "age_s": 2,
    }
    assert items["sensor.p1_energy_import"]["kind"] == "energie"
    assert items["sensor.p1_energy_import"]["unit"] == "kWh"
    settings_body = (await client.get(f"{API}/instellingen", headers=headers)).json()
    assert settings_body["ha"] == {"configured": True}
    assert {r["id"]: r["kind"] for r in settings_body["roles"]} == instellingen.ROLES
    # Only what exists and looks like a sensor is kept
    wrong = {"sensoren": {"x": "sensor.a"}}
    r = await client.put(f"{API}/instellingen", json=wrong, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "energie_rol"
    for bad in ("light.kitchen", "sensor.a/../../config", "sensor.A", "sensor.a?x=1"):
        r = await client.put(
            f"{API}/instellingen", json={"sensoren": {"zon_vermogen": bad}}, headers=headers
        )
        assert r.status_code == 422 and r.json()["detail"]["code"] == "energie_sensor", bad
    r = await client.put(
        f"{API}/instellingen",
        json={"sensoren": {"zon_vermogen": "sensor.inverter_input_power"}, "max_leeftijd_s": 5},
        headers=headers,
    )
    assert r.status_code == 422


async def test_nu_in_een_beeld(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers)
    body = await now(client, headers)
    assert body["status"] == "ok"
    # 3200 W solar, 2140 W goes to the grid: the house uses 1060 W
    assert (body["zon_w"], body["afname_w"], body["injectie_w"], body["huis_w"]) == (
        3200,
        0,
        2140,
        1060,
    )
    assert body["at"] == fake.now.isoformat()
    sun = body["readings"]["zon_vermogen"]
    assert sun["state"] == "ok" and sun["value"] == 3200 and sun["unit"] == "W"
    assert sun["name"] == "Huawei omvormer" and sun["age_s"] == 2
    # Evening: nothing from the roof, everything from the grid
    fake.put("sensor.inverter_input_power", "0", "W", "Huawei omvormer")
    fake.put("sensor.p1_power_consumption", "0.850", "kW", "P1 afname")
    fake.put("sensor.p1_power_production", "0", "kW", "P1 injectie")
    body = await now(client, headers)
    assert (body["zon_w"], body["afname_w"], body["injectie_w"], body["huis_w"]) == (0, 850, 0, 850)


async def test_een_sensor_voor_het_net(client, admin, rt, fake):
    headers, _ = admin
    fake.put("sensor.grid", "-1500", "W", "Net")
    sensors = {"afname_vermogen": "sensor.grid", "zon_vermogen": "sensor.inverter_input_power"}
    await turn_on(client, headers, sensors=sensors)
    body = await now(client, headers)
    assert (body["afname_w"], body["injectie_w"], body["huis_w"]) == (0, 1500, 1700)
    fake.put("sensor.grid", "400", "W", "Net")
    body = await now(client, headers)
    assert (body["afname_w"], body["injectie_w"], body["huis_w"]) == (400, 0, 3600)


async def test_een_oude_waarde_is_nooit_actueel(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers)
    # The P1 meter went silent 20 minutes ago; Home Assistant still has its last values
    fake.put("sensor.p1_power_consumption", "0.000", "kW", "P1 afname", age_s=1200)
    fake.put("sensor.p1_power_production", "2.140", "kW", "P1 injectie", age_s=1200)
    body = await now(client, headers)
    assert body["status"] == "onvolledig"
    assert (body["afname_w"], body["injectie_w"], body["huis_w"]) == (None, None, None)
    assert body["zon_w"] == 3200
    old = body["readings"]["injectie_vermogen"]
    assert old["state"] == "oud" and old["age_s"] == 1200 and old["value"] == 2140
    assert old["at"] == (fake.now - timedelta(seconds=1200)).isoformat()
    # Just inside the limit it counts, just outside it does not; the admin sets the limit
    for age, status in ((299, "ok"), (302, "onvolledig")):
        fake.put("sensor.p1_power_consumption", "0.000", "kW", "P1 afname", age_s=age)
        fake.put("sensor.p1_power_production", "2.140", "kW", "P1 injectie", age_s=age)
        assert (await now(client, headers))["status"] == status, age
    await turn_on(client, headers, max_leeftijd_s=3600)
    assert (await now(client, headers))["injectie_w"] == 2140


async def test_een_waarde_die_gelijk_blijft_op_een_meter_die_leeft(client, admin, rt, fake):
    """Home Assistant only tells when a value last changed. At night the injection is 0 kW for
    hours: that is current as long as another sensor of the same meter still changes."""
    headers, _ = admin
    await turn_on(client, headers)
    fake.put("sensor.inverter_input_power", "0", "W", "Huawei omvormer")
    fake.put("sensor.p1_power_consumption", "0.412", "kW", "P1 afname")
    fake.put("sensor.p1_power_production", "0.000", "kW", "P1 injectie", age_s=6 * 3600)
    body = await now(client, headers)
    assert body["status"] == "ok"
    assert (body["afname_w"], body["injectie_w"], body["huis_w"]) == (412, 0, 412)
    still = body["readings"]["injectie_vermogen"]
    assert still["state"] == "ok" and still["via"] == "meter" and still["age_s"] == 6 * 3600
    assert "via" not in body["readings"]["afname_vermogen"]
    # The inverter is another device: the living meter says nothing about it
    fake.put("sensor.inverter_input_power", "1800", "W", "Huawei omvormer", age_s=900)
    body = await now(client, headers)
    assert body["zon_w"] is None and body["readings"]["zon_vermogen"]["state"] == "oud"
    assert body["huis_w"] is None and body["afname_w"] == 412
    # Sensors that are not from one meter: each is judged on its own
    fake.put("sensor.inverter_input_power", "0", "W", "Huawei omvormer")
    await turn_on(client, headers, zelfde_meter=False)
    body = await now(client, headers)
    assert body["injectie_w"] is None and body["huis_w"] is None and body["afname_w"] == 412
    assert body["readings"]["injectie_vermogen"]["state"] == "oud"


async def test_de_tijd_van_de_laatste_melding_als_home_assistant_die_geeft(client, admin, rt, fake):
    """`last_reported` can be later than the last change; the latest of the moments counts.
    Home Assistant before 2024.3 does not have the field at all."""
    headers, _ = admin
    await turn_on(client, headers, zelfde_meter=False)
    fake.put("sensor.p1_power_production", "2.140", "kW", "P1 injectie", age_s=1200)
    reported = (fake.now - timedelta(seconds=20)).isoformat()
    fake.states["sensor.p1_power_production"]["last_reported"] = reported
    body = await now(client, headers)
    assert body["injectie_w"] == 2140 and body["readings"]["injectie_vermogen"]["age_s"] == 20
    fake.with_reported = False
    body = await now(client, headers)
    assert body["injectie_w"] is None and body["readings"]["injectie_vermogen"]["age_s"] == 1200
    assert body["zon_w"] == 3200 and body["afname_w"] == 0


async def test_geen_waarde_verkeerde_eenheid_of_weg(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers)
    for state in ("unavailable", "unknown", "", "n/a"):
        fake.put("sensor.inverter_input_power", state, "W", "Huawei omvormer")
        body = await now(client, headers)
        assert body["zon_w"] is None and body["huis_w"] is None, state
        assert body["readings"]["zon_vermogen"]["state"] == "geen_waarde"
        assert body["status"] == "onvolledig"
    fake.put("sensor.inverter_input_power", "21.5", "°C", "Huawei omvormer")
    body = await now(client, headers)
    assert body["readings"]["zon_vermogen"]["state"] == "eenheid" and body["zon_w"] is None
    del fake.states["sensor.inverter_input_power"]
    body = await now(client, headers)
    assert body["readings"]["zon_vermogen"] == {
        "entity_id": "sensor.inverter_input_power",
        "state": "ontbreekt",
        "value": None,
    }
    assert body["zon_w"] is None and body["afname_w"] == 0 and body["injectie_w"] == 2140


async def test_omvormer_die_slaapt_telt_alleen_als_nul_als_dat_gekozen_is(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers, zon_stil_is_nul=True)
    fake.put("sensor.inverter_input_power", "unavailable", "W", "Huawei omvormer")
    fake.put("sensor.p1_power_consumption", "0.300", "kW", "P1 afname")
    fake.put("sensor.p1_power_production", "0", "kW", "P1 injectie")
    body = await now(client, headers)
    assert body["status"] == "ok" and body["zon_aangenomen"] is True
    assert (body["zon_w"], body["huis_w"]) == (0, 300)
    assert body["readings"]["zon_vermogen"]["state"] == "geen_waarde"
    # An inverter that stays on reports 0 W all night: the same
    fake.put("sensor.inverter_input_power", "0", "W", "Huawei omvormer", age_s=4 * 3600)
    body = await now(client, headers)
    assert body["status"] == "ok" and body["zon_aangenomen"] is True and body["zon_w"] == 0
    # An old value other than 0 is never assumed: it stays unknown
    fake.put("sensor.inverter_input_power", "900", "W", "Huawei omvormer", age_s=4000)
    body = await now(client, headers)
    assert body["zon_w"] is None and body["huis_w"] is None and "zon_aangenomen" not in body
    assert body["status"] == "onvolledig"
    # Without the choice of the admin, 0 W that does not change is not current either
    await turn_on(client, headers)
    fake.put("sensor.inverter_input_power", "0", "W", "Huawei omvormer", age_s=4 * 3600)
    body = await now(client, headers)
    assert body["zon_w"] is None and body["status"] == "onvolledig"


async def test_home_assistant_onbereikbaar_geeft_geen_cijfers(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers)
    assert (await now(client, headers))["status"] == "ok"
    fake.down = True
    body = await now(client, headers)
    assert body["status"] == "onbereikbaar" and body["code"] == "energie_onbereikbaar"
    assert body["readings"] == {}
    assert [body[k] for k in ("zon_w", "afname_w", "injectie_w", "huis_w")] == [None] * 4
    fake.down, fake.status = False, 500
    body = await now(client, headers)
    assert body["status"] == "onbereikbaar" and body["code"] == "energie_ha_fout"
    assert body["huis_w"] is None
    fake.status = 200
    await client.put(f"{PLUGIN}/options", json={"values": {"ha_token": "wrong"}}, headers=headers)
    body = await now(client, headers)
    assert body["status"] == "onbereikbaar" and body["code"] == "energie_token"
    r = await client.get(f"{API}/sensoren", headers=headers)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "energie_token"


async def test_alleen_lezen_en_niet_vaker_dan_nodig(client, admin, rt, fake):
    headers, _ = admin
    await turn_on(client, headers)
    await client.get(f"{API}/sensoren", headers=headers)
    nu.forget()
    fake.calls.clear()
    for _ in range(5):
        assert (await client.get(f"{API}/nu", headers=headers)).json()["status"] == "ok"
    # Five viewers within a few seconds: one reading, one request per sensor
    assert sorted(fake.calls) == sorted(("GET", f"/api/states/{e}") for e in SENSORS.values())
    await client.get(f"{API}/sensoren", headers=headers)
    assert {method for method, _ in fake.calls} == {"GET"}


async def test_iedereen_ziet_het_alleen_een_beheerder_stelt_in(client, admin, rt, fake, settings):
    headers, _ = admin
    await turn_on(client, headers)
    async with maker(settings)() as session:
        await create_user(session, "huisgenoot@example.nl")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "huisgenoot@example.nl", "password": PASSWORD}
    )
    other = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await now(client, other))["huis_w"] == 1060
    assert (await client.get(f"{API}/instellingen", headers=other)).status_code == 403
    assert (await client.get(f"{API}/sensoren", headers=other)).status_code == 403
    r = await client.put(f"{API}/instellingen", json={"sensoren": {}}, headers=other)
    assert r.status_code == 403
    assert (await client.get(f"{API}/nu")).status_code == 401


def test_de_klok_van_home_assistant_telt():
    """The age of a reading is measured on the clock of Home Assistant (its Date header): two
    machines whose clocks differ do not make a fresh value old or an old one fresh."""
    there = datetime.now(UTC).replace(microsecond=0) + timedelta(minutes=10)
    r = httpx.Response(200, headers={"Date": format_datetime(there, usegmt=True)})
    assert ha.clock(r) == there
    reading = ha.parse(
        "sensor.x",
        {
            "state": "5",
            "attributes": {"unit_of_measurement": "W"},
            "last_reported": (there - timedelta(seconds=20)).isoformat(),
        },
    )
    assert nu.judge(reading, "vermogen", ha.clock(r), 300)["state"] == "ok"
    # A Date header that is far off (a proxy, a dead clock battery) is not believed
    far = httpx.Response(200, headers={"Date": "Mon, 01 Jan 2001 00:00:00 GMT"})
    assert abs((ha.clock(far) - datetime.now(UTC)).total_seconds()) < 5
    assert abs((ha.clock(httpx.Response(200)) - datetime.now(UTC)).total_seconds()) < 5


def test_getallen_en_eenheden():
    assert ha.number("1.5") == 1.5 and ha.number("nan") is None and ha.number("inf") is None
    assert ha.number(None) is None and ha.number("1e400") is None
    kw = ha.parse("sensor.x", {"state": "1.234", "attributes": {"unit_of_measurement": "kW"}})
    assert kw.kind == "vermogen" and kw.reported is None
    assert nu.judge(kw, "vermogen", datetime.now(UTC), 300)["state"] == "oud"
    wh = ha.parse("sensor.y", {"state": "1500", "attributes": {"unit_of_measurement": "Wh"}})
    assert wh.kind == "energie"
    judged = nu.judge(wh, "energie", datetime.now(UTC), 300)
    assert judged["value"] == 1.5
    assert ha.parse("sensor.z", None).found is False
    assert instellingen.clean({"sensoren": {"zon_vermogen": 5, "x": "sensor.a"}}) == {
        "sensoren": {},
        "max_leeftijd_s": 300,
        "zelfde_meter": True,
        "zon_stil_is_nul": False,
    }
