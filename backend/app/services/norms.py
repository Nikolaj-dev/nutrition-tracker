"""Daily norms are computed, never entered: they follow the latest weight and the user's fixed profile.

Calories: Mifflin–St Jeor BMR × activity = maintenance; the limit and the corridor floor are fixed shares of it.
Macros: protein per kg of body weight, fat as a share of the limit, carbs take the remaining calories.
"""

from dataclasses import dataclass
from datetime import date

from app.db.models import UserSettings

# The user's profile is part of the code on purpose: the app must compute norms without any outside input.
HEIGHT_CM = 180
MALE = True
BIRTH_YEAR = 2003
ACTIVITY = 1.375  # light: desk job, 1–3 workouts or walks a week

LIMIT_SHARE = 0.83  # weight loss: limit ~17 % below maintenance
CORRIDOR_SHARE = 0.72  # floor of the corridor ~28 % below maintenance
PROTEIN_G_PER_KG = 1.6
FAT_SHARE = 0.25
FIBER_G_PER_1000_KCAL = 14
WATER_ML_PER_KG = 30
KCAL_ROUND = 10


@dataclass(frozen=True)
class Norms:
    age: int
    weight_kg: float
    bmr: int
    maintenance_calories: int
    daily_calorie_target: int
    calorie_corridor_min: int
    protein_target_g: int
    fat_target_g: int
    carbs_target_g: int
    fiber_target_g: int
    daily_water_target_ml: int


def age_on(day: date) -> int:
    return day.year - BIRTH_YEAR


def to_step(value: float, step: int) -> int:
    return int(round(value / step) * step)


def compute(weight_kg: float, day: date) -> Norms:
    age = age_on(day)
    bmr = 10 * weight_kg + 6.25 * HEIGHT_CM - 5 * age + (5 if MALE else -161)
    maintenance = to_step(bmr * ACTIVITY, KCAL_ROUND)
    limit = to_step(maintenance * LIMIT_SHARE, KCAL_ROUND)
    protein = round(weight_kg * PROTEIN_G_PER_KG)
    fat = round(limit * FAT_SHARE / 9)
    return Norms(
        age=age,
        weight_kg=weight_kg,
        bmr=round(bmr),
        maintenance_calories=maintenance,
        daily_calorie_target=limit,
        calorie_corridor_min=to_step(maintenance * CORRIDOR_SHARE, KCAL_ROUND),
        protein_target_g=protein,
        fat_target_g=fat,
        carbs_target_g=max(round((limit - protein * 4 - fat * 9) / 4), 0),
        fiber_target_g=round(limit / 1000 * FIBER_G_PER_1000_KCAL),
        daily_water_target_ml=to_step(weight_kg * WATER_ML_PER_KG, 50),
    )


TARGET_FIELDS = (
    "daily_calorie_target",
    "calorie_corridor_min",
    "maintenance_calories",
    "daily_water_target_ml",
    "protein_target_g",
    "fat_target_g",
    "carbs_target_g",
    "fiber_target_g",
)


def apply(row: UserSettings, day: date) -> bool:
    """Writes the computed norms into the settings row; True when something changed."""
    norms = compute(float(row.current_weight_kg), day)
    changed = False
    for key in TARGET_FIELDS:
        value = getattr(norms, key)
        if getattr(row, key) != value:
            setattr(row, key, value)
            changed = True
    return changed


def basis(row: UserSettings, day: date) -> dict:
    norms = compute(float(row.current_weight_kg), day)
    return {
        "height_cm": HEIGHT_CM,
        "age": norms.age,
        "sex": "male" if MALE else "female",
        "activity": ACTIVITY,
        "weight_kg": round(norms.weight_kg, 1),
        "bmr": norms.bmr,
        "protein_g_per_kg": PROTEIN_G_PER_KG,
        "fat_share": FAT_SHARE,
        "water_ml_per_kg": WATER_ML_PER_KG,
    }
