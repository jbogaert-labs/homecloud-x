"""Migration 0086 (what wger had on top: kinds of sets and days, templates, several weigh-ins a
day, ...): existing rows stay where they are on both databases, a downgrade keeps the last
weigh-in and measurement of a day and takes nothing else along, and going up again gives the
same schema as the models."""

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import get_engine
from app.models import (
    Base,
    BodyWeight,
    FoodItem,
    FoodLog,
    FoodMeal,
    FoodMealItem,
    FoodPlan,
    WorkoutExercise,
    WorkoutMeasure,
    WorkoutMeasureCat,
    WorkoutRoutine,
    WorkoutRoutineItem,
    WorkoutSession,
    WorkoutSet,
)
from tests.factories import create_user, maker
from tests.test_migration_0006 import migrate

pytestmark = pytest.mark.anyio

NEW = {
    "workout_routine": {"is_template", "shared", "day_types"},
    "workout_routine_item": {"set_type", "weight_unit"},
    "workout_set": {"set_type", "weight_unit"},
    "workout_measure_cat": {"group_name", "chart"},
    "workout_measure": {"time"},
    "body_weight": {"time"},
    "food_item": {"nutriscore", "vegan", "vegetarian"},
    "food_plan": {"goal_units"},
}
TABLES = (
    *NEW,
    "workout_exercise",
    "workout_session",
    "food_meal",
    "food_meal_item",
    "food_log",
)
DAY, NEXT = date(2026, 11, 1), date(2026, 11, 2)


async def _fill(settings) -> None:
    async with maker(settings)() as s:
        user = await create_user(s, "sporter@example.com")
        exercise = WorkoutExercise(owner_id=user.id, name="Zercher", category="benen")
        routine = WorkoutRoutine(owner_id=user.id, name="5x5", day_types={"A": "emom"})
        template = WorkoutRoutine(owner_id=user.id, name="Sjabloon", is_template=True, shared=True)
        waist = WorkoutMeasureCat(owner_id=user.id, name="Taille", unit="cm")
        upper = WorkoutMeasureCat(
            owner_id=user.id, name="Bovendruk", unit="mmHg", group_name="Bloeddruk", chart="bar"
        )
        plan = FoodPlan(
            owner_id=user.id, name="Cut", goal_units={"fat": {"unit": "pct", "value": 30}}
        )
        tofu = FoodItem(owner_id=user.id, name="Tofu", nutriscore="a", vegan=True, vegetarian=True)
        egg = FoodItem(owner_id=user.id, name="Eieren")
        s.add_all([exercise, routine, template, waist, upper, plan, tofu, egg])
        await s.flush()
        training = WorkoutSession(
            owner_id=user.id, routine_id=routine.id, started_at=datetime(2026, 11, 2, tzinfo=UTC)
        )
        meal = FoodMeal(plan_id=plan.id, name="Ontbijt")
        s.add_all([training, meal])
        await s.flush()
        s.add_all(
            [
                WorkoutRoutineItem(
                    routine_id=routine.id, day="A", exercise_id=exercise.id,
                    set_type="warmup", weight_unit="plates",
                ),
                WorkoutRoutineItem(routine_id=template.id, day="A", exercise_id=exercise.id),
                WorkoutSet(session_id=training.id, exercise_id=exercise.id, reps=5, weight=60,
                           set_type="dropset", weight_unit="kmh"),
                WorkoutSet(session_id=training.id, exercise_id=exercise.id, reps=5, weight=60),
                BodyWeight(owner_id=user.id, day=DAY, time="", weight=80.5),
                BodyWeight(owner_id=user.id, day=DAY, time="07:30", weight=80.1),
                BodyWeight(owner_id=user.id, day=DAY, time="21:00", weight=81.0),
                BodyWeight(owner_id=user.id, day=NEXT, time="", weight=79.0),
                WorkoutMeasure(cat_id=waist.id, day=DAY, time="", value=86),
                WorkoutMeasure(cat_id=upper.id, day=DAY, time="08:00", value=124),
                WorkoutMeasure(cat_id=upper.id, day=DAY, time="20:00", value=131),
                WorkoutMeasure(cat_id=upper.id, day=NEXT, time="09:00", value=127),
                FoodMealItem(meal_id=meal.id, item_id=tofu.id, grams=100),
                FoodLog(owner_id=user.id, day=DAY, item_id=egg.id),
            ]
        )  # fmt: skip
        await s.commit()


async def _state(settings) -> tuple[dict[str, int], dict[str, set[str]], dict[str, list]]:
    """Per table the number of rows and which of the new columns it has, and the weigh-ins and
    measurements as (day, value)."""

    def columns(connection) -> dict[str, set[str]]:
        found = {t: {c["name"] for c in sa.inspect(connection).get_columns(t)} for t in NEW}
        return {t: found[t] & NEW[t] for t in NEW}

    async with get_engine(settings).connect() as conn:
        rows = {
            t: (await conn.execute(sa.text(f"SELECT count(*) FROM {t}"))).scalar_one()
            for t in TABLES
        }
        values = {
            "body_weight": [
                (str(d)[:10], w)
                for d, w in await conn.execute(
                    sa.text("SELECT day, weight FROM body_weight ORDER BY day, weight")
                )
            ],
            "workout_measure": [
                (str(d)[:10], v)
                for d, v in await conn.execute(
                    sa.text("SELECT day, value FROM workout_measure ORDER BY day, value")
                )
            ],
        }
        return rows, await conn.run_sync(columns), values


async def _twice_a_day(settings, time: str) -> bool:
    """Whether a second weigh-in on a day that has one is accepted."""
    async with get_engine(settings).begin() as conn:
        owner = (await conn.execute(sa.text("SELECT owner_id FROM body_weight"))).scalars().first()
        row = {"id": "6f1d7a3e9c0b4d5e8f2a1b3c4d5e6f70", "owner": owner, "day": NEXT, "note": ""}
        extra = ', "time"' if time else ""
        value = f", '{time}'" if time else ""
        try:
            async with conn.begin_nested():
                await conn.execute(
                    sa.text(
                        "INSERT INTO body_weight (id, owner_id, day, weight, note"
                        f"{extra}) VALUES (:id, :owner, :day, 78.5, :note{value})"
                    ).bindparams(sa.bindparam("day", type_=sa.Date)),
                    row,
                )
        except sa.exc.IntegrityError:
            return False
        await conn.execute(sa.text("DELETE FROM body_weight WHERE weight = 78.5"))
        return True


async def test_down_and_up_again(settings):
    await _fill(settings)
    rows, columns, values = await _state(settings)
    assert columns == NEW
    assert rows["body_weight"] == 4 and rows["workout_measure"] == 4
    assert await _twice_a_day(settings, "07:00")

    # Back to 0085: the columns go, one weigh-in and measurement per day stays (the last one)
    await migrate(settings, command.downgrade, "0085")
    back, columns, values = await _state(settings)
    assert columns == dict.fromkeys(NEW, set())
    assert values["body_weight"] == [("2026-11-01", 81.0), ("2026-11-02", 79.0)]
    assert values["workout_measure"] == [
        ("2026-11-01", 86.0), ("2026-11-01", 131.0), ("2026-11-02", 127.0)
    ]  # fmt: skip
    # Nothing else moved: no table that points to a changed one lost a row
    assert {t: n for t, n in back.items() if t not in ("body_weight", "workout_measure")} == {
        t: n for t, n in rows.items() if t not in ("body_weight", "workout_measure")
    }
    assert not await _twice_a_day(settings, "")  # one per day again

    # And up: as an install from before this migration
    await migrate(settings, command.upgrade, "head")
    up, columns, values = await _state(settings)
    assert columns == NEW and up == back
    assert await _twice_a_day(settings, "07:00")
    async with maker(settings)() as s:
        assert {w.time for w in (await s.scalars(sa.select(BodyWeight))).all()} == {""}
        assert {m.time for m in (await s.scalars(sa.select(WorkoutMeasure))).all()} == {""}
        routines = (await s.scalars(sa.select(WorkoutRoutine))).all()
        assert {(r.is_template, r.shared, tuple(r.day_types)) for r in routines} == {
            (False, False, ())
        }
        items = (await s.scalars(sa.select(WorkoutRoutineItem))).all()
        assert {(i.set_type, i.weight_unit) for i in items} == {("", "")} and len(items) == 2
        sets = (await s.scalars(sa.select(WorkoutSet))).all()
        assert {(x.set_type, x.weight_unit) for x in sets} == {("", "")} and len(sets) == 2
        cats = (await s.scalars(sa.select(WorkoutMeasureCat))).all()
        assert {(c.group_name, c.chart) for c in cats} == {("", "")}
        food = (await s.scalars(sa.select(FoodItem))).all()
        assert {(f.nutriscore, f.vegan, f.vegetarian) for f in food} == {("", None, None)}
        assert (await s.scalars(sa.select(FoodPlan))).one().goal_units is None

    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        found = await conn.run_sync(diff)
    mine = [d for d in found if any(t in str(d) for t in NEW)]
    assert mine == [], mine
