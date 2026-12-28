"""Migration 0085 (the wger ids the import remembers become text): the numbers keep their digits,
everything that points to a routine, an exercise, a measurement or a plan stays where it is (on
SQLite too, where a copy of the table would take those rows along), and a downgrade gives the
numbers back."""

from datetime import UTC, date, datetime

import pytest
import sqlalchemy as sa
from alembic import command

from app.db import get_engine
from app.models import (
    FoodItem,
    FoodLog,
    FoodMeal,
    FoodPlan,
    WorkoutExercise,
    WorkoutMeasure,
    WorkoutMeasureCat,
    WorkoutPhoto,
    WorkoutRoutine,
    WorkoutRoutineItem,
    WorkoutSession,
    WorkoutSet,
)
from tests.factories import create_file, create_user, maker
from tests.test_migration_0006 import migrate

pytestmark = pytest.mark.anyio

# An id of wger 2.6 or later
NEW = "01a2bcd0-27b0-7ba9-b5b4-b0d438f4b4d9"
TABLES = (
    "workout_exercise",
    "workout_routine",
    "workout_measure_cat",
    "workout_photo",
    "food_plan",
    "food_log",
)
POINTING = (
    "workout_routine_item",
    "workout_session",
    "workout_set",
    "workout_measure",
    "food_meal",
)


async def _fill(settings) -> None:
    day = date(2026, 11, 1)
    async with maker(settings)() as s:
        user = await create_user(s, "sporter@example.com")
        photo = await create_file(s, user, name="voor.jpg", data=b"foto", mime="image/jpeg")
        exercise = WorkoutExercise(
            owner_id=user.id, name="Zercher", category="benen", wger_id="999"
        )
        routine = WorkoutRoutine(owner_id=user.id, name="5x5", wger_id="7")
        s.add_all([exercise, routine])
        await s.flush()
        training = WorkoutSession(
            owner_id=user.id, routine_id=routine.id, started_at=datetime(2026, 11, 2, tzinfo=UTC)
        )
        waist = WorkoutMeasureCat(owner_id=user.id, name="Taille", unit="cm", wger_id="3")
        calf = WorkoutMeasureCat(owner_id=user.id, name="Kuit", unit="cm", wger_id=NEW)
        plan = FoodPlan(owner_id=user.id, name="Cut", wger_id="4")
        later = FoodPlan(owner_id=user.id, name="Bulk", wger_id=NEW)
        own = FoodPlan(owner_id=user.id, name="Zelf gemaakt")
        egg = FoodItem(owner_id=user.id, name="Eieren")
        s.add_all([training, waist, calf, plan, later, own, egg])
        await s.flush()
        s.add_all(
            [
                WorkoutRoutineItem(routine_id=routine.id, day="A", exercise_id=exercise.id),
                WorkoutSet(session_id=training.id, exercise_id=exercise.id, reps=5, weight=60),
                WorkoutMeasure(cat_id=waist.id, day=day, value=84.5),
                WorkoutMeasure(cat_id=calf.id, day=day, value=38),
                WorkoutPhoto(owner_id=user.id, node_id=photo.id, day=day, wger_id="5"),
                FoodMeal(plan_id=plan.id, name="Ontbijt"),
                FoodMeal(plan_id=later.id, name="Avond"),
                FoodLog(owner_id=user.id, day=day, item_id=egg.id, wger_id="70"),
                FoodLog(owner_id=user.id, day=day, item_id=egg.id, wger_id=NEW),
            ]
        )
        await s.commit()


async def _state(settings) -> tuple[dict[str, list], dict[str, int], set[str]]:
    """Per table the wger ids, per table the number of rows, and the kinds of column."""

    def kinds(connection) -> set[str]:
        columns = {t: sa.inspect(connection).get_columns(t) for t in TABLES}
        found = {
            t: next(c["type"] for c in cols if c["name"] == "wger_id")
            for t, cols in columns.items()
        }
        return {
            "number" if isinstance(k, sa.Integer) else f"text {k.length}" for k in found.values()
        }

    async with get_engine(settings).connect() as conn:
        ids = {
            t: sorted(
                (
                    await conn.execute(
                        sa.text(f"SELECT wger_id FROM {t} WHERE wger_id IS NOT NULL")
                    )
                ).scalars(),
                key=str,
            )
            for t in TABLES
        }
        rows = {
            t: (await conn.execute(sa.text(f"SELECT count(*) FROM {t}"))).scalar_one()
            for t in TABLES + POINTING
        }
        return ids, rows, await conn.run_sync(kinds)


async def test_numbers_become_text_and_nothing_else_moves(settings):
    await _fill(settings)
    ids, rows, kinds = await _state(settings)
    assert kinds == {"text 60"}
    assert ids["workout_measure_cat"] == [NEW, "3"] and ids["food_log"] == [NEW, "70"]
    assert rows["workout_routine_item"] == rows["workout_set"] == rows["workout_session"] == 1
    assert rows["workout_measure"] == 2 and rows["food_meal"] == 2

    # Back to 0084: numbers again, an id that is not a number is forgotten
    await migrate(settings, command.downgrade, "0084")
    ids, back, kinds = await _state(settings)
    assert kinds == {"number"}
    assert ids == {
        "workout_exercise": [999],
        "workout_routine": [7],
        "workout_measure_cat": [3],
        "workout_photo": [5],
        "food_plan": [4],
        "food_log": [70],
    }
    assert back == rows

    # And up again, as an install that imported from wger 2.5 before this migration
    await migrate(settings, command.upgrade, "head")
    ids, up, kinds = await _state(settings)
    assert kinds == {"text 60"}
    assert ids == {
        "workout_exercise": ["999"],
        "workout_routine": ["7"],
        "workout_measure_cat": ["3"],
        "workout_photo": ["5"],
        "food_plan": ["4"],
        "food_log": ["70"],
    }
    assert up == rows
    async with maker(settings)() as s:
        routine = (await s.scalars(sa.select(WorkoutRoutine))).one()
        item = (await s.scalars(sa.select(WorkoutRoutineItem))).one()
        assert routine.wger_id == "7" and item.routine_id == routine.id
        plans = {p.name: p.wger_id for p in (await s.scalars(sa.select(FoodPlan))).all()}
        assert plans == {"Cut": "4", "Bulk": None, "Zelf gemaakt": None}
