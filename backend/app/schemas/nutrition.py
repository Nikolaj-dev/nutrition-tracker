from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.timeutil import as_zone
from app.services.ids import ENTRY_ID_RE


def default_water(entry_type: str, grams: float, protein: float, fat: float, carbs: float, fiber: float) -> float:
    """Water a drink actually carries when nobody estimated it: the volume minus its dry matter."""
    if entry_type != "drink":
        return 0.0
    return round(max(0.0, grams - (protein + fat + carbs + fiber)), 1)


class EntryIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    recorded_at: datetime
    consumed_date: date | None = None
    entry_type: Literal["food", "drink"]
    item_name: str = Field(max_length=300)
    amount_text: str = Field(default="", max_length=200)
    grams_est: float = Field(default=0, ge=0, le=100000)
    calories: float = Field(ge=0, le=100000)
    calories_dev: float = Field(default=0, ge=0, le=100000)
    protein: float = Field(default=0, ge=0, le=10000)
    fat: float = Field(default=0, ge=0, le=10000)
    carbs: float = Field(default=0, ge=0, le=10000)
    fiber: float = Field(default=0, ge=0, le=10000)
    water_ml: float | None = Field(default=None, ge=0, le=100000)

    @field_validator("id", mode="before")
    @classmethod
    def blank_id(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str | None) -> str | None:
        if value is not None and not ENTRY_ID_RE.fullmatch(value):
            raise ValueError("id должен быть вида YYYY-MM-DD_HH-MM-SS или YYYY-MM-DD_HH-MM-SS_N")
        return value

    @field_validator("item_name", "amount_text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return " ".join(value.split())

    @model_validator(mode="after")
    def fill_defaults(self) -> "EntryIn":
        if not self.item_name:
            raise ValueError("Название не может быть пустым")
        self.recorded_at = as_zone(self.recorded_at).replace(microsecond=0)
        if self.consumed_date is None:
            self.consumed_date = self.recorded_at.date()
        if self.water_ml is None:
            self.water_ml = default_water(self.entry_type, self.grams_est, self.protein, self.fat, self.carbs, self.fiber)
        return self


class EntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recorded_at: datetime | None = None
    consumed_date: date | None = None
    entry_type: Literal["food", "drink"]
    item_name: str = Field(max_length=300)
    amount_text: str = Field(default="", max_length=200)
    grams_est: float = Field(default=0, ge=0, le=100000)
    calories: float = Field(default=0, ge=0, le=100000)
    calories_dev: float = Field(default=0, ge=0, le=100000)
    protein: float = Field(default=0, ge=0, le=10000)
    fat: float = Field(default=0, ge=0, le=10000)
    carbs: float = Field(default=0, ge=0, le=10000)
    fiber: float = Field(default=0, ge=0, le=10000)
    water_ml: float | None = Field(default=None, ge=0, le=100000)
    # Set by the offline queue: a replayed request with the same id returns the entry created the first time.
    client_id: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[\w-]+$")

    @field_validator("item_name", "amount_text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return " ".join(value.split())

    @model_validator(mode="after")
    def name_required(self) -> "EntryCreate":
        if not self.item_name:
            raise ValueError("Название не может быть пустым")
        return self


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    daily_calorie_target: int | None = Field(default=None, gt=0, le=20000)
    calorie_corridor_min: int | None = Field(default=None, ge=0, le=20000)
    maintenance_calories: int | None = Field(default=None, gt=0, le=20000)
    daily_water_target_ml: int | None = Field(default=None, gt=0, le=20000)
    protein_target_g: int | None = Field(default=None, gt=0, le=2000)
    fat_target_g: int | None = Field(default=None, gt=0, le=2000)
    carbs_target_g: int | None = Field(default=None, gt=0, le=2000)
    fiber_target_g: int | None = Field(default=None, gt=0, le=2000)
    current_weight_kg: float | None = Field(default=None, gt=0, le=500)

    @model_validator(mode="after")
    def at_least_one(self) -> "SettingsPatch":
        if not self.model_dump(exclude_none=True):
            raise ValueError("Нужно передать хотя бы одно поле")
        return self


class WaterDelta(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
    delta_ml: int = Field(ge=-5000, le=5000)


class WeightIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weight_kg: float = Field(gt=0, le=500)


class PresetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=300)
    entry_type: Literal["food", "drink"] = "food"
    amount_text: str = Field(default="", max_length=200)
    grams_est: float = Field(default=0, ge=0, le=100000)
    calories: float = Field(default=0, ge=0, le=100000)
    calories_dev: float = Field(default=0, ge=0, le=100000)
    protein: float = Field(default=0, ge=0, le=10000)
    fat: float = Field(default=0, ge=0, le=10000)
    carbs: float = Field(default=0, ge=0, le=10000)
    fiber: float = Field(default=0, ge=0, le=10000)
    water_ml: float | None = Field(default=None, ge=0, le=100000)

    @field_validator("name", "amount_text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return " ".join(value.split())

    @model_validator(mode="after")
    def name_required(self) -> "PresetCreate":
        if not self.name:
            raise ValueError("Название не может быть пустым")
        return self


class PresetApply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: date
