"""Import the nutrition part of wger (REST API v2, with the user's own API key).

- **plans** (`/api/v2/nutritionplan/`): name, goals (kcal, protein, carbohydrates, fat, fibre),
  tracking only, start and end;
- **meals** (`/api/v2/meal/`, `/api/v2/mealitem/`) of each plan, in the order wger shows them
  (by time);
- **diary** (`/api/v2/nutritiondiary/`): what you ate, with the time and the comment;
- **ingredients** (`/api/v2/ingredient/{id}/`): only those in a meal or the diary, with the
  values per 100 g, the Nutri-Score and whether wger knows them as vegan or vegetarian; a
  portion (`/api/v2/ingredientweightunit/{id}/`) becomes grams.

An id of wger is kept as text (`app.workouts.wger.ref`): from wger 2.6 on plans, meals, meal
items and diary lines have a UUID instead of a number. When the ids here are still the numbers
of before and wger only has the new ones, a plan is found again by its name and start and a
diary line by its moment, ingredient and amount: an import after that upgrade creates no
duplicates either.

Importing again creates no duplicates (wger_id on plan and diary, source_id on ingredient). A
diary line that is already here keeps what it has, unless `refresh` is asked: then it is written
again from wger, and the ingredients of an earlier import get their Nutri-Score, vegan and
vegetarian. `source` counts what wger itself has, to compare before you turn wger off.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import netguard
from app.models import FoodItem, FoodLog, FoodMeal, FoodMealItem, FoodPlan
from app.workouts import wger as w


@dataclass
class Summary:
    plans: int = 0
    meals: int = 0
    items: int = 0
    log: int = 0
    skipped: int = 0
    source: dict[str, int] = field(default_factory=dict)
    # Diary lines written again (`refresh`)
    refreshed: int = 0


def flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def nutriscore(value: Any) -> str:
    """The Nutri-Score of wger ("a" to "e") as one letter, "" when wger has none."""
    text = str(value or "").strip().lower()
    return text if text in ("a", "b", "c", "d", "e") else ""


class Ingredients:
    def __init__(
        self, session: AsyncSession, owner: uuid.UUID, api: w.Wger, *, refresh: bool = False
    ):
        self.session = session
        self.owner = owner
        self.api = api
        self.refresh = refresh
        self.by_wger: dict[str, uuid.UUID] = {}
        self.by_code: dict[str, uuid.UUID] = {}
        self.units: dict[str, float | None] = {}
        self.rows: dict[uuid.UUID, FoodItem] = {}
        self.seen: set[str] = set()
        self.created = 0

    async def load(self) -> None:
        for it in (
            await self.session.scalars(select(FoodItem).where(FoodItem.owner_id == self.owner))
        ).all():
            if it.source == "wger" and it.source_id:
                self.by_wger[it.source_id] = it.id
                self.rows[it.id] = it
            if it.barcode:
                self.by_code.setdefault(it.barcode, it.id)

    async def _again(self, iid: str) -> None:
        """`refresh`: an ingredient of an earlier import gets what that import did not take:
        the Nutri-Score, vegan and vegetarian. What is filled in here stays."""
        row = self.rows.get(self.by_wger[iid])
        if row is None or iid in self.seen:
            return
        self.seen.add(iid)
        try:
            info = await self.api.get(f"/api/v2/ingredient/{iid}/")
        except w.NotThere:
            return
        if not isinstance(info, dict):
            return
        if not row.nutriscore:
            row.nutriscore = nutriscore(info.get("nutriscore"))
        if row.vegan is None:
            row.vegan = flag(info.get("is_vegan"))
        if row.vegetarian is None:
            row.vegetarian = True if row.vegan else flag(info.get("is_vegetarian"))

    async def get(self, iid: str) -> uuid.UUID | None:
        if iid in self.by_wger:
            if self.refresh:
                await self._again(iid)
            return self.by_wger[iid]
        try:
            info = await self.api.get(f"/api/v2/ingredient/{iid}/")
        except w.NotThere:
            return None
        if not isinstance(info, dict):
            return None
        code = str(info.get("code") or "")[:32]
        if code and code in self.by_code:
            self.by_wger[iid] = self.by_code[code]
            return self.by_code[code]
        sodium = w.num(info.get("sodium"))
        vegan = flag(info.get("is_vegan"))
        it = FoodItem(
            owner_id=self.owner,
            name=(str(info.get("name") or "") or f"wger-ingrediënt {iid}")[:200],
            brand=str(info.get("brand") or "")[:120],
            barcode=code,
            kcal=w.num(info.get("energy")) or 0.0,
            protein=w.num(info.get("protein")) or 0.0,
            carbs=w.num(info.get("carbohydrates")) or 0.0,
            sugar=w.num(info.get("carbohydrates_sugar")),
            fat=w.num(info.get("fat")) or 0.0,
            sat_fat=w.num(info.get("fat_saturated")),
            fiber=w.num(info.get("fiber")),
            salt=round(sodium * 2.5, 3) if sodium is not None else None,
            unit_name="",
            unit_g=None,
            source="wger",
            source_id=iid,
            favorite=False,
            nutriscore=nutriscore(info.get("nutriscore")),
            vegan=vegan,
            # What is vegan is vegetarian too, also when wger only says the first
            vegetarian=True if vegan else flag(info.get("is_vegetarian")),
        )
        self.session.add(it)
        await self.session.flush()
        self.created += 1
        self.by_wger[iid] = it.id
        if code:
            self.by_code[code] = it.id
        return it.id

    async def grams(self, amount: Any, unit: Any) -> float | None:
        a = w.num(amount)
        if a is None:
            return None
        uid = w.ref(unit)
        if uid is None:
            return a
        if uid not in self.units:
            try:
                u = await self.api.get(f"/api/v2/ingredientweightunit/{uid}/")
            except w.NotThere:
                u = None
            g = w.num(u.get("gram")) if isinstance(u, dict) else None
            n = w.num(u.get("amount")) if isinstance(u, dict) else None
            self.units[uid] = g * (n or 1) if g else None
        per = self.units[uid]
        return round(a * per, 1) if per else None


async def take_over(
    session: AsyncSession,
    owner: uuid.UUID,
    base: str,
    key: str,
    tz: ZoneInfo,
    *,
    allow_lan: bool,
    refresh: bool = False,
) -> Summary:
    """allow_lan: a wger in the own network: for an admin, and for everyone when an admin named
    that wger (`app.workouts.wger.lan_allowed`).
    refresh: also write the diary lines of an earlier import again, as wger has them now."""
    if not key.strip():
        raise w.WgerError("geen API-sleutel")
    out = Summary()
    async with httpx.AsyncClient(
        transport=w.transport() or netguard.transport(allow_lan),
        event_hooks=netguard.hooks(allow_lan),
    ) as client:
        api = w.Wger(client, base, key.strip())
        try:
            plans = await api.pages("/api/v2/nutritionplan/")
        except w.NotThere as exc:
            raise w.WgerError("deze wger heeft geen voeding") from exc
        meals = await _pages(api, "/api/v2/meal/")
        mitems = await _pages(api, "/api/v2/mealitem/")
        diary = await _pages(api, "/api/v2/nutritiondiary/", by_id=True)
        out.source = {"plans": len(plans), "meals": len(meals), "log": len(diary)}
        ing = Ingredients(session, owner, api, refresh=refresh)
        await ing.load()

        mine = {
            p.wger_id: p
            for p in (
                await session.scalars(select(FoodPlan).where(FoodPlan.owner_id == owner))
            ).all()
            if p.wger_id is not None
        }
        # wger 2.6 gave every plan a new id: a plan that still carries a number here while
        # wger has no number left is found again by its name and start
        renumbered: dict[tuple[str, Any], list[FoodPlan]] = {}
        if not any(pid.isdigit() for p in plans if (pid := w.ref(p.get("id"))) is not None):
            for wid in sorted((x for x in mine if x.isdigit()), key=int):
                renumbered.setdefault((mine[wid].name, mine[wid].start), []).append(mine[wid])
        plan_ids: dict[str, uuid.UUID] = {}
        for p in plans:
            pid = w.ref(p.get("id"))
            if pid is None:
                continue
            name = (str(p.get("description") or "") or f"Plan {pid}")[:120]
            start = w.parse_day(p.get("start")) or w.parse_day(p.get("creation_date"))
            plan = mine.get(pid)
            if plan is None and renumbered.get((name, start)):
                # Two plans with one name and start: each finds one (a plan is written again)
                plan = renumbered[(name, start)].pop(0)
                plan.wger_id = pid
            if plan is None:
                plan = FoodPlan(owner_id=owner, wger_id=pid, name="")
                session.add(plan)
            plan.name = name
            plan.goal_kcal = w.num(p.get("goal_energy"))
            plan.goal_protein = w.num(p.get("goal_protein"))
            plan.goal_carbs = w.num(p.get("goal_carbohydrates"))
            plan.goal_fat = w.num(p.get("goal_fat"))
            plan.goal_fiber = w.num(p.get("goal_fiber"))
            plan.only_log = bool(p.get("only_logging"))
            plan.start = start
            plan.end = w.parse_day(p.get("end"))
            # The goals of wger are grams: a unit chosen here before (% or g per kg) goes
            plan.goal_units = None
            await session.flush()
            await session.execute(delete(FoodMeal).where(FoodMeal.plan_id == plan.id))
            plan_ids[pid] = plan.id
            out.plans += 1

        meal_ids: dict[str, uuid.UUID] = {}
        meal_names: dict[str, str] = {}
        places: dict[uuid.UUID, int] = {}
        for m in sorted(meals, key=_meal_order):
            plan_id = plan_ids.get(w.ref(m.get("plan")) or "")
            mid = w.ref(m.get("id"))
            if plan_id is None or mid is None:
                continue
            t = str(m.get("time") or "")[:5]
            name = (str(m.get("name") or "") or t or f"Maaltijd {mid}")[:60]
            fm = FoodMeal(plan_id=plan_id, name=name, time=t, position=places.get(plan_id, 0))
            places[plan_id] = fm.position + 1
            session.add(fm)
            await session.flush()
            meal_ids[mid] = fm.id
            meal_names[mid] = name
            out.meals += 1
        for pos, mi in enumerate(mitems):
            meal_id = meal_ids.get(w.ref(mi.get("meal")) or "")
            iid = w.ref(mi.get("ingredient"))
            if meal_id is None or iid is None:
                continue
            item = await ing.get(iid)
            grams = await ing.grams(mi.get("amount"), mi.get("weight_unit"))
            if item is None or grams is None:
                out.skipped += 1
                continue
            session.add(FoodMealItem(meal_id=meal_id, item_id=item, grams=grams, position=pos))

        known = {
            row.wger_id: row
            for row in (
                await session.scalars(
                    select(FoodLog).where(FoodLog.owner_id == owner, FoodLog.wger_id.is_not(None))
                )
            ).all()
            if row.wger_id is not None
        }
        # The same for the diary: a line that still carries a number is found again by its
        # moment, ingredient and amount
        old: dict[tuple[Any, str, uuid.UUID, float], list[FoodLog]] = {}
        if not any(did.isdigit() for d in diary if (did := w.ref(d.get("id"))) is not None):
            for wid, row in known.items():
                if wid.isdigit():
                    old.setdefault((row.day, row.time, row.item_id, row.grams), []).append(row)
        for d in diary:
            did = w.ref(d.get("id"))
            iid = w.ref(d.get("ingredient"))
            if did is None or iid is None:
                out.skipped += 1
                continue
            line = known.get(did)
            if line is not None and not refresh:
                out.log += 1
                continue
            at = w.parse_dt(d.get("datetime"), tz)
            item = await ing.get(iid)
            grams = await ing.grams(d.get("amount"), d.get("weight_unit"))
            if at is None or item is None or grams is None:
                out.skipped += 1
                continue
            local: datetime = at.astimezone(tz)
            values: dict[str, Any] = {
                "day": local.date(),
                "time": local.strftime("%H:%M"),
                "meal": meal_names.get(w.ref(d.get("meal")) or "", ""),
                "item_id": item,
                "grams": grams,
                "note": str(d.get("comment") or "")[:200],
            }
            if line is None:
                same = old.get((values["day"], values["time"], item, grams))
                if same:
                    line = same.pop()
                    line.wger_id = did
                    if not refresh:
                        out.log += 1
                        continue
            if line is None:
                session.add(FoodLog(owner_id=owner, wger_id=did, **values))
            else:
                for name, value in values.items():
                    setattr(line, name, value)
                out.refreshed += 1
            out.log += 1
        out.items = ing.created
    await session.commit()
    return out


def _meal_order(meal: dict[str, Any]) -> tuple[bool, str, float, int, str]:
    """The meals of a plan as wger shows them: by time (one without a time last), then in the
    order they were made."""
    t = str(meal.get("time") or "")
    mid = meal.get("id")
    number = mid if isinstance(mid, int) and not isinstance(mid, bool) else 0
    return not t, t, w.num(meal.get("order")) or 0.0, number, str(mid or "")


async def _pages(api: w.Wger, path: str, by_id: bool = False) -> list[dict[str, Any]]:
    try:
        return await (api.every(path) if by_id else api.pages(path))
    except w.NotThere:
        return []
