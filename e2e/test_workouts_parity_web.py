"""Workouts and Nutrition in the browser, the parts that came with turning wger off: kinds of
sets, units and extra fields in a training, a training without a connection, own templates that
are shared, the start screen, several weigh-ins and measurements a day, measurements in groups,
and in Nutrition the Nutri-Score, the filters, goals per kg or as a share of the energy, and a
plan that is copied and printed. The API tests are in api/tests/test_workouts_parity.py,
test_wger_parity.py and test_voeding.py."""

from __future__ import annotations

import re
from typing import Any

import pytest
from playwright.sync_api import expect

from conftest import Account, Server

pytestmark = pytest.mark.p6

API = "/api/v1/workouts"
FOOD = "/api/v1/voeding"
DAY = "2026-12-01"


def _exercises(server: Server, who: Account) -> dict[str, str]:
    """The exercises someone sees, by their Dutch name."""
    rows = server.call(who, "GET", f"{API}/exercises", expect=200).json()
    return {e["name"]: e["id"] for e in rows}


def _training(
    server: Server, who: Account, name: str, items: list[dict[str, Any]], **more: Any
) -> str:
    """A routine with one day and an open training of that day; gives the id of the training."""
    day = items[0]["day"]
    body = {"name": name, "items": items, **more}
    routine = server.call(who, "POST", f"{API}/routines", json=body, expect=201).json()
    start = {"routine_id": routine["id"], "day": day}
    return server.call(who, "POST", f"{API}/sessions", json=start, expect=201).json()["id"]


def _sets(server: Server, who: Account, training: str) -> list[dict[str, Any]]:
    return server.call(who, "GET", f"{API}/sessions/{training}", expect=200).json()["sets"]


def _exercise(page: Any, name: str) -> Any:
    """The block of one exercise in an open training."""
    heading = page.get_by_role("heading", name=name, exact=True)
    return page.locator("section.wo-exercise").filter(has=heading)


def _state(page: Any) -> Any:
    """The line that says whether the training is saved."""
    return page.locator(".wo-session-head").get_by_role("status")


def _toast(page: Any, text: str) -> Any:
    """A message that pops up (the same words are also read out by a hidden live region)."""
    return page.get_by_role("region", name="Meldingen").get_by_text(text)


def test_kinds_of_sets_units_and_extra_fields(browsers, server: Server, user_factory) -> None:
    sam = user_factory(name="Sam Soorten")
    ex = _exercises(server, sam)
    training = _training(
        server,
        sam,
        "Circuit",
        [
            {
                "day": "Ronde",
                "exercise_id": ex["Bankdrukken"],
                "sets": 2,
                "reps": "5",
                "weight": 60,
            },
            {"day": "Ronde", "exercise_id": ex["Plank"], "sets": 1},
        ],
        day_types={"Ronde": "amrap"},
    )
    page = browsers.context_as(sam).new_page()
    page.goto(f"/sport/workouts/training/{training}")

    # The kind of day of the routine, with what it means
    head = page.locator(".wo-session-head")
    expect(head.locator(".wo-chip")).to_have_text("AMRAP")
    expect(head).to_contain_text("Zoveel rondes of herhalingen als je kunt binnen de tijd.")

    # A warm-up set: its letter stands next to the number of the set
    bench = _exercise(page, "Bankdrukken")
    bench.get_by_label("Soort van set 1").select_option("warmup")
    expect(bench.locator(".wo-settag")).to_have_text("O")

    # The weights of this exercise in plates of a machine: the heading changes, the number stays
    expect(bench.get_by_role("columnheader", name="Gewicht (kg)")).to_be_visible()
    bench.get_by_label("Eenheid bij Bankdrukken").select_option("plates")
    expect(bench.get_by_role("columnheader", name="Platen")).to_be_visible()
    expect(bench.get_by_label("Gewicht van set 1")).to_have_value("60")
    bench.get_by_label("Gewicht van set 1").fill("4")

    # A time exercise asks for seconds only; a weight is a field to add
    plank = _exercise(page, "Plank")
    expect(plank.get_by_label("Seconden van set 1")).to_be_visible()
    expect(plank.get_by_label("Gewicht van set 1")).to_have_count(0)
    plank.get_by_label("Veld toevoegen bij Plank").select_option("weight")
    plank.get_by_label("Gewicht van set 1").fill("10")
    plank.get_by_label("Seconden van set 1").fill("45")
    expect(_state(page)).to_contain_text("· Opgeslagen")

    # After a reload everything is as it was typed; the added field is there by itself
    page.reload()
    expect(bench.get_by_label("Soort van set 1")).to_have_value("warmup")
    expect(bench.get_by_label("Eenheid bij Bankdrukken")).to_have_value("plates")
    expect(bench.get_by_label("Gewicht van set 1")).to_have_value("4")
    expect(plank.get_by_label("Gewicht van set 1")).to_have_value("10")
    expect(plank.get_by_label("Seconden van set 1")).to_have_value("45")

    sets = _sets(server, sam, training)
    first, second = (s for s in sets if s["exercise_id"] == ex["Bankdrukken"])
    assert (first["set_type"], first["weight_unit"], first["weight"]) == ("warmup", "plates", 4)
    assert (second["set_type"], second["weight_unit"], second["weight"]) == ("", "plates", 60)
    (held,) = (s for s in sets if s["exercise_id"] == ex["Plank"])
    assert (held["weight"], held["seconds"], held["weight_unit"]) == (10, 45, "")


def test_training_goes_on_without_a_connection(browsers, server: Server, user_factory) -> None:
    olaf = user_factory(name="Olaf Offline")
    ex = _exercises(server, olaf)
    item = {"day": "A", "exercise_id": ex["Bankdrukken"], "sets": 2, "reps": "5", "weight": 50}
    training = _training(server, olaf, "Kelder", [item])
    path = f"**{API}/sessions/{training}"
    page = browsers.context_as(olaf).new_page()
    page.goto(f"/sport/workouts/training/{training}")
    expect(page.get_by_label("Gewicht van set 1")).to_have_value("50")

    def cut(route: Any) -> None:
        # Saving fails the way it does without a network; reading still works, so that the
        # page itself can be loaded again
        if route.request.method == "PUT":
            route.abort("internetdisconnected")
        else:
            route.continue_()

    def online() -> None:
        page.evaluate("() => window.dispatchEvent(new Event('online'))")

    # The connection drops: the training says so and keeps what is typed
    page.route(path, cut)
    page.get_by_label("Gewicht van set 1").fill("55")
    page.get_by_label("Set 1 gedaan").check()
    expect(page.locator("p.wo-offline")).to_contain_text("Geen verbinding. Je kunt gewoon verder")
    expect(_state(page)).to_contain_text("Wacht op verbinding")
    before = _sets(server, olaf, training)[0]
    assert (before["weight"], before["done"]) == (50, False)

    # It is on this device: a reload shows it again, still waiting
    page.reload()
    expect(page.get_by_label("Gewicht van set 1")).to_have_value("55")
    expect(page.get_by_label("Set 1 gedaan")).to_be_checked()
    expect(page.locator("p.wo-offline")).to_be_visible()

    # The connection is back: the browser says so and the training is saved
    page.unroute(path)
    online()
    expect(page.locator("p.wo-offline")).to_have_count(0)
    expect(_state(page)).to_contain_text("· Opgeslagen")
    after = _sets(server, olaf, training)[0]
    assert (after["weight"], after["done"]) == (55, True)

    # Typed without a connection and then left the training: the other screens send it
    page.route(path, cut)
    page.get_by_label("Herhalingen van set 2").fill("7")
    expect(_state(page)).to_contain_text("Wacht op verbinding")
    with page.expect_event("requestfailed", lambda r: r.method == "PUT"):
        page.get_by_role("link", name="Overzicht", exact=True).click()
    assert _sets(server, olaf, training)[1]["reps"] == 5
    page.unroute(path)
    online()
    sent = "De verbinding is terug: 1 training van dit toestel is opgeslagen."
    expect(_toast(page, sent)).to_be_visible()
    assert _sets(server, olaf, training)[1]["reps"] == 7


def test_own_templates_are_shared_and_used(browsers, server: Server, user_factory) -> None:
    tess = user_factory(name="Tess Sjabloon")
    uma = user_factory(name="Uma Gebruikt")
    ex = _exercises(server, tess)
    item = {
        "day": "Push",
        "exercise_id": ex["Bankdrukken"],
        "sets": 3,
        "reps": "8",
        "weight": 40,
        "set_type": "dropset",
    }
    body = {"name": "Schema van Tess", "items": [item]}
    routine = server.call(tess, "POST", f"{API}/routines", json=body, expect=201).json()

    # A routine as a template of your own
    page = browsers.context_as(tess).new_page()
    page.goto(f"/sport/workouts/schema/{routine['id']}")
    page.get_by_role("button", name="Bewaren als sjabloon").click()
    expect(_toast(page, "Bewaard als sjabloon.")).to_be_visible()

    def card(of: Any, part: str) -> Any:
        """The template in one part of the dialog Uit een sjabloon."""
        dialog = of.get_by_role("dialog", name="Sjablonen")
        return (
            dialog.get_by_role("region", name=part)
            .get_by_role("listitem")
            .filter(has_text="Schema van Tess")
        )

    # It is under Schema's → Uit een sjabloon, and not in the list of routines twice
    page.get_by_role("link", name="Schema's", exact=True).click()
    expect(page.get_by_role("link", name="Schema van Tess")).to_have_count(1)
    page.get_by_role("button", name="Uit een sjabloon").click()
    mine = card(page, "Mijn sjablonen")
    expect(mine).to_contain_text("Bankdrukken 3×8")
    expect(mine.locator(".wo-chip")).to_have_count(0)

    # Before it is shared, someone else does not see it
    other = browsers.context_as(uma).new_page()
    other.goto("/sport/workouts/schemas")
    other.get_by_role("button", name="Uit een sjabloon").click()
    dialog = other.get_by_role("dialog", name="Sjablonen")
    expect(dialog.get_by_role("region", name="Kant-en-klare schema's")).to_be_visible()
    expect(dialog.get_by_text("Schema van Tess")).to_have_count(0)
    dialog.get_by_role("button", name="Sluiten", exact=True).last.click()

    # Shared: the other user sees whose it is and takes it as a routine of her own
    mine.get_by_role("button", name="Delen", exact=True).click()
    expect(mine.get_by_role("button", name="Niet meer delen")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(mine.locator(".wo-chip")).to_have_text("Gedeeld")
    other.get_by_role("button", name="Uit een sjabloon").click()
    theirs = card(other, "Gedeeld door anderen")
    expect(theirs).to_contain_text("Gedeeld door Tess Sjabloon")
    expect(theirs.get_by_role("button", name="Delen")).to_have_count(0)
    theirs.get_by_role("button", name="Dit schema nemen").click()
    expect(other).to_have_url(re.compile(r"/sport/workouts/schema/[0-9a-f-]{36}$"))
    expect(other.get_by_label("Naam", exact=True)).to_have_value("Schema van Tess")
    expect(other.get_by_label("Soort set van Bankdrukken")).to_have_value("dropset")
    taken = server.call(uma, "GET", f"{API}/routines", expect=200).json()
    assert [r["name"] for r in taken] == ["Schema van Tess"]

    # No longer shared: it is gone for the other user, the routine she took stays
    mine.get_by_role("button", name="Niet meer delen").click()
    expect(mine.get_by_role("button", name="Delen", exact=True)).to_be_visible()
    other.goto("/sport/workouts/schemas")
    expect(other.get_by_role("link", name="Schema van Tess")).to_have_count(1)
    other.get_by_role("button", name="Uit een sjabloon").click()
    dialog = other.get_by_role("dialog", name="Sjablonen")
    expect(dialog.get_by_role("region", name="Kant-en-klare schema's")).to_be_visible()
    expect(dialog.get_by_text("Schema van Tess")).to_have_count(0)


def test_start_screen_weigh_ins_and_reminders(browsers, server: Server, user_factory) -> None:
    mia = user_factory(name="Mia Meet")
    page = browsers.context_as(mia).new_page()
    page.goto("/sport/workouts")
    expect(page.get_by_role("heading", name="Trainingen per week")).to_be_visible()

    # The start screen: one block away, two more, and the measurements above the weight
    page.get_by_role("button", name="Startscherm aanpassen").click()
    d = page.get_by_role("dialog", name="Startscherm aanpassen")
    d.get_by_role("checkbox", name="Trainingen per week").uncheck()
    d.get_by_role("checkbox", name="Lichaamsgewicht").check()
    d.get_by_role("checkbox", name="Laatste maten").check()
    d.get_by_role("button", name="Laatste maten omhoog").click()
    d.get_by_role("button", name="Opslaan").click()
    expect(page.get_by_role("heading", name="Trainingen per week")).to_have_count(0)
    expect(page.get_by_role("heading", name="Laatste maten")).to_be_visible()
    expect(page.get_by_text("Geen wegingen in de laatste drie maanden.")).to_be_visible()
    home = ["numbers", "start", "recent", "measures", "weight"]
    assert server.call(mia, "GET", f"{API}/profile", expect=200).json()["home"] == home

    # Two weigh-ins on one day, each with its hour
    page.get_by_role("link", name="Naar gewicht").click()
    for hour, kg in (("07:30", "82,4"), ("21:15", "83,1")):
        page.get_by_label("Uur", exact=True).fill(hour)
        page.get_by_label("Gewicht (kg)").fill(kg)
        page.get_by_role("button", name="Bewaren").click()
        expect(page.locator(".wo-list")).to_contain_text(f"{kg} kg")
    rows = page.locator(".wo-list li")
    expect(rows).to_have_count(2)
    expect(rows.nth(0)).to_contain_text("83,1 kg")
    expect(rows.nth(0)).to_contain_text("21:15")
    expect(rows.nth(1)).to_contain_text("07:30")
    weights = server.call(mia, "GET", f"{API}/weight", expect=200).json()
    assert [(w["time"], w["weight"]) for w in weights] == [("07:30", 82.4), ("21:15", 83.1)]
    assert len({w["day"] for w in weights}) == 1

    # One of the two away: the other one of that day stays
    page.get_by_role("button", name=re.compile(r"^Gewicht van .*07:30 weghalen$")).click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("83,1 kg")

    # The start screen now draws the weight
    page.get_by_role("link", name="Overzicht", exact=True).click()
    expect(page.get_by_role("heading", name="Lichaamsgewicht")).to_be_visible()
    expect(page.get_by_text("Geen wegingen in de laatste drie maanden.")).to_have_count(0)

    # Reminders are settings; saving them leaves the start screen as it was picked
    page.get_by_role("button", name="Instellingen").click()
    d = page.get_by_role("dialog", name="Instellingen van Workouts")
    d.get_by_label("Wegen: na hoeveel dagen zonder weging").fill("3")
    d.get_by_label("Schema: hoeveel dagen voor het afloopt").fill("7")
    d.get_by_role("button", name="Opslaan").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    profile = server.call(mia, "GET", f"{API}/profile", expect=200).json()
    assert (profile["remind_weigh_days"], profile["remind_routine_days"]) == (3, 7)
    assert profile["home"] == home


def test_measurements_in_groups_with_bars(browsers, server: Server, user_factory) -> None:
    bo = user_factory(name="Bo Maten")
    profile = server.call(bo, "GET", f"{API}/profile", expect=200).json()
    server.call(bo, "PUT", f"{API}/profile", json={**profile, "height_cm": 180}, expect=200)
    page = browsers.context_as(bo).new_page()
    page.goto("/sport/workouts/lichaam/maten")

    def kind(name: str, unit: str, group: str = "", bars: bool = False) -> None:
        page.get_by_role("button", name="Nieuwe maat").click()
        d = page.get_by_role("dialog", name="Nieuwe maat")
        d.get_by_label("Naam (bijv. Taille)").fill(name)
        d.get_by_label("Eenheid (bijv. cm of %)").fill(unit)
        d.get_by_label("Groep").fill(group)
        if bars:
            d.get_by_label("Grafiek").select_option("bar")
        d.get_by_role("button", name="Opslaan").click()
        expect(page.get_by_role("dialog")).to_have_count(0)

    def value(of: str, hour: str, v: str) -> None:
        form = page.locator("form.wo-entry")
        form.get_by_label("Maat", exact=True).select_option(label=of)
        form.get_by_label("Uur", exact=True).fill(hour)
        form.get_by_label("Waarde").fill(v)
        form.get_by_role("button", name="Bewaren").click()
        expect(form.get_by_label("Waarde")).to_have_value("")

    def names() -> list[str]:
        return [c["name"] for c in server.call(bo, "GET", f"{API}/measures", expect=200).json()]

    def block(name: str) -> Any:
        heading = page.get_by_role("heading", name=name, exact=True)
        return page.locator("section.wo-card").filter(has=heading)

    kind("Taille", "cm")
    kind("Bovendruk", "mmHg", "Bloeddruk")
    kind("Onderdruk", "mmHg", "Bloeddruk")
    kind("Stappen", "", bars=True)

    # The two of one group stand together under its name, in the list and in the form; what
    # is in no group stands together as well
    expect(page.get_by_role("heading", name="Bloeddruk", exact=True)).to_be_visible()
    expect(page.locator("form.wo-entry optgroup[label='Bloeddruk'] option")).to_have_count(2)
    shown = page.locator("section.wo-card .wo-day-head h2")
    expect(shown).to_have_text(["Taille (cm)", "Stappen", "Bovendruk (mmHg)", "Onderdruk (mmHg)"])

    # The order within a group is yours: the lower pressure above the upper one
    with page.expect_response(lambda r: r.url.endswith("/measures/order")):
        page.get_by_role("button", name="Onderdruk omhoog").click()
    assert names() == ["Taille", "Stappen", "Onderdruk", "Bovendruk"]
    page.reload()
    expect(shown).to_have_text(["Taille (cm)", "Stappen", "Onderdruk (mmHg)", "Bovendruk (mmHg)"])
    expect(page.get_by_role("button", name="Onderdruk omhoog")).to_be_disabled()
    expect(page.get_by_role("button", name="Stappen omhoog")).to_be_enabled()

    # Two values on one day, drawn as bars
    value("Stappen", "08:00", "4000")
    value("Stappen", "20:00", "9000")
    steps = block("Stappen").locator(".wo-list li")
    expect(steps).to_have_count(2)
    expect(steps.nth(0)).to_contain_text("9.000")
    expect(steps.nth(0)).to_contain_text("20:00")
    expect(steps.nth(1)).to_contain_text("08:00")
    chart = page.locator("svg.wo-line")
    expect(chart.locator("rect")).to_have_count(2)
    expect(chart.locator("circle")).to_have_count(0)

    # A waist in cm gives the waist-to-height ratio next to the weight: 81 / 180 = 0,45
    value("Taille (cm)", "", "81")
    expect(block("Taille (cm)").locator(".wo-list li")).to_contain_text("81 cm")
    expect(chart.locator("circle")).to_have_count(1)
    page.get_by_role("link", name="Gewicht", exact=True).click()
    ratio = page.locator(".wo-stats div").filter(has_text="Taille-lengteverhouding")
    expect(ratio).to_contain_text("0,45")
    expect(ratio).to_contain_text("gezond")


FOODS = [
    {
        "name": "Linzen",
        "kcal": 116,
        "protein": 9,
        "carbs": 20,
        "fat": 0.4,
        "nutriscore": "a",
        "vegan": True,
        "vegetarian": True,
    },
    {
        "name": "Kaas",
        "kcal": 356,
        "protein": 25,
        "carbs": 0,
        "fat": 28,
        "nutriscore": "d",
        "vegan": False,
        "vegetarian": True,
    },
    {
        "name": "Worst",
        "kcal": 300,
        "protein": 12,
        "carbs": 1,
        "fat": 27,
        "nutriscore": "e",
        "vegan": False,
        "vegetarian": False,
    },
    {"name": "Onbekend poeder", "kcal": 100, "protein": 5, "carbs": 10, "fat": 2},
]


def test_nutrition_scores_filters_and_goals(browsers, server: Server, user_factory) -> None:
    nina = user_factory(name="Nina Nutri")
    for food in FOODS:
        server.call(nina, "POST", f"{FOOD}/items", json=food, expect=201)
    weigh = {"day": DAY, "time": "", "weight": 80, "note": ""}
    server.call(nina, "PUT", f"{API}/weight", json=weigh, expect=200)
    page = browsers.context_as(nina).new_page()
    # Printing opens a dialog of the browser: count the calls instead
    page.add_init_script("window.__prints = 0; window.print = () => { window.__prints += 1; };")
    page.goto("/sport/voeding/middelen")

    # What is known of a food stands next to its name
    rows = page.locator(".wo-list li")
    expect(rows).to_have_count(4)
    lentils = rows.filter(has_text="Linzen")
    expect(lentils.locator(".vo-score")).to_contain_text("Nutri-Score A")
    expect(lentils.locator(".vo-diet")).to_have_text("vegan")
    expect(rows.filter(has_text="Kaas").locator(".vo-diet")).to_have_text("vegetarisch")
    expect(rows.filter(has_text="Onbekend poeder").locator(".vo-badges")).to_have_count(0)

    # The filters: vegan counts as vegetarian, and what is not known does not pass
    filters = page.get_by_role("group", name="Filters")
    filters.get_by_label("Vegetarisch").check()
    expect(rows).to_have_count(2)
    expect(rows.filter(has_text="Worst")).to_have_count(0)
    filters.get_by_label("Vegan").check()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Linzen")
    filters.get_by_label("Vegan").uncheck()
    filters.get_by_label("Vegetarisch").uncheck()
    filters.get_by_label("Nutri-Score").select_option("d")
    expect(rows).to_have_count(2)
    filters.get_by_label("Nutri-Score").select_option("b")
    expect(rows).to_have_count(1)

    # Filled in on the form of the food, it passes: vegan makes it vegetarian too
    filters.get_by_label("Nutri-Score").select_option("")
    rows.filter(has_text="Onbekend poeder").get_by_role("button", name="Wijzigen").click()
    d = page.get_by_role("dialog", name="Voedingsmiddel wijzigen")
    d.get_by_label("Nutri-Score").select_option("b")
    d.get_by_label("Vegan").select_option("yes")
    expect(d.get_by_label("Vegetarisch")).to_have_value("yes")
    d.get_by_role("button", name="Opslaan").click()
    filters.get_by_label("Vegan").check()
    expect(rows).to_have_count(2)
    expect(rows.filter(has_text="Onbekend poeder").locator(".vo-score")).to_contain_text(
        "Nutri-Score B"
    )

    # A plan: protein per kg of body weight, fat as a share of the energy, carbohydrates in
    # grams. At 80 kg and 2400 kcal: 160 g, 80 g and 250 g, together 2360 kcal or 98 %
    page.get_by_role("link", name="Plannen", exact=True).click()
    page.get_by_role("button", name="Nieuw plan").click()
    d = page.get_by_role("dialog", name="Nieuw plan")
    d.get_by_label("Naam").fill("Opbouw")
    d.get_by_label("Energie (kcal)").fill("2400")
    d.get_by_label("Eenheid van het doel voor Eiwit").select_option("gkg")
    d.get_by_label("Eiwit (g/kg)").fill("2")
    expect(d.get_by_text("Nu 160 g, bij 80 kg")).to_be_visible()
    d.get_by_label("Eenheid van het doel voor Vet").select_option("pct")
    d.get_by_label("Vet (%)").fill("30")
    expect(d.get_by_text("Nu 80 g", exact=True)).to_be_visible()
    d.get_by_label("Koolhydraten (g)").fill("250")
    expect(
        d.get_by_text("Eiwit, koolhydraten en vet zijn samen 98 % van je energiedoel.")
    ).to_be_visible()
    d.get_by_role("button", name="Opslaan").click()

    def plan(name: str) -> Any:
        heading = page.get_by_role("heading", name=name, exact=True)
        return page.locator(".wo-cards > li").filter(has=heading)

    made = plan("Opbouw")
    expect(made).to_contain_text("Energie 2.400 kcal")
    expect(made).to_contain_text("Eiwit 160 g (2 g per kg)")
    expect(made).to_contain_text("Vet 80 g (30 % van de energie)")
    saved = server.call(nina, "GET", f"{FOOD}/plans", expect=200).json()[0]
    assert saved["goal_units"] == {
        "protein": {"unit": "gkg", "value": 2},
        "fat": {"unit": "pct", "value": 30},
    }
    assert (saved["goals"]["protein"], saved["goals"]["fat"], saved["goals"]["carbs"]) == (
        160,
        80,
        250,
    )

    # The grams follow the weight: at 85 kg the same plan asks for 170 g
    server.call(
        nina, "PUT", f"{API}/weight", json={**weigh, "day": "2026-12-02", "weight": 85}, expect=200
    )
    page.reload()
    expect(made).to_contain_text("Eiwit 170 g (2 g per kg)")

    # A copy has the same goals and a name of its own
    made.get_by_role("button", name="Kopiëren").click()
    expect(_toast(page, "Gekopieerd als Opbouw (kopie)")).to_be_visible()
    expect(plan("Opbouw (kopie)")).to_contain_text("Vet 80 g (30 % van de energie)")

    # Printing: the sheet is only there for the paper, and the page is not on the paper
    made.get_by_role("button", name="Afdrukken").click()
    page.wait_for_function("() => window.__prints === 1")
    sheet = page.locator("body > article.vo-sheet")
    expect(sheet).to_have_count(1)
    expect(sheet).to_be_hidden()
    page.emulate_media(media="print")
    expect(sheet).to_be_visible()
    expect(sheet.locator("h1")).to_have_text("Opbouw")
    expect(sheet).to_contain_text("Eiwit 170 g (2 g per kg)")
    expect(page.locator("#root")).to_be_hidden()
    page.emulate_media(media="screen")
    page.evaluate("() => window.dispatchEvent(new Event('afterprint'))")
    expect(sheet).to_have_count(0)

    # The diary counts towards the goals of the plan, and the filters are in its food picker
    page.get_by_role("link", name="Dagboek", exact=True).click()
    expect(page.locator(".vo-goals")).to_contain_text("0 van 170 g")
    page.get_by_role("button", name="Eten toevoegen").click()
    d = page.get_by_role("dialog", name="Eten toevoegen")
    d.get_by_role("group", name="Filters").get_by_label("Vegan").check()
    expect(d.get_by_role("button", name=re.compile("Linzen"))).to_be_visible()
    expect(d.get_by_role("button", name=re.compile("Kaas"))).to_have_count(0)


def test_import_dialogs_know_the_address_of_the_admin(
    browsers, server: Server, admin: Account, user_factory
) -> None:
    wim = user_factory(name="Wim Wger")
    options = "/api/v1/admin/plugins/workouts/options"

    def address(value: str) -> None:
        server.call(admin, "PUT", options, json={"values": {"wger_url": value}}, expect=200)

    # An admin names the wger of the house: every user finds it filled in, in both dialogs
    address("http://192.168.1.20:8000/")
    try:
        page = browsers.context_as(wim).new_page()
        page.goto("/sport/workouts")
        page.get_by_role("button", name="Overnemen uit wger").click()
        d = page.get_by_role("dialog", name="Overnemen uit wger", exact=True)
        expect(d.get_by_label("Adres van wger")).to_have_value("http://192.168.1.20:8000")
        expect(
            d.get_by_label("Ook trainingen die al overgenomen zijn opnieuw schrijven")
        ).not_to_be_checked()
        d.get_by_role("button", name="Sluiten", exact=True).last.click()

        page.goto("/sport/voeding")
        page.get_by_role("button", name="Overnemen uit wger").click()
        d = page.get_by_role("dialog", name="Voeding overnemen uit wger")
        expect(d.get_by_label("Adres van wger")).to_have_value("http://192.168.1.20:8000")
        expect(
            d.get_by_label("Ook dagboekregels die al overgenomen zijn opnieuw schrijven")
        ).not_to_be_checked()
    finally:
        address("")
