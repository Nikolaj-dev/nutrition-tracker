from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.timeutil import as_zone
from app.services.ids import ENTRY_ID_RE
from app.services.photos import normalize_photo_ref


class InboxEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    recorded_at: datetime
    consumed_date: date | None = None
    entry_type: Literal["food", "drink"]
    item_name: str = Field(max_length=300)
    amount_text: str = Field(default="", max_length=200)
    grams_est: float = Field(ge=0, le=100000)
    calories: float = Field(ge=0, le=100000)
    protein: float = Field(ge=0, le=10000)
    fat: float = Field(ge=0, le=10000)
    carbs: float = Field(ge=0, le=10000)
    photo_file_id: str | None = None
    photo_url: str | None = None
    photo: str | dict | None = None

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not ENTRY_ID_RE.fullmatch(value):
            raise ValueError("id должен быть вида YYYY-MM-DD_HH-MM-SS или YYYY-MM-DD_HH-MM-SS_N")
        return value

    @field_validator("item_name", "amount_text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def name_required(self) -> "InboxEntry":
        if not self.item_name:
            raise ValueError("Название не может быть пустым")
        self.photo_file_id = normalize_photo_ref(self.photo_file_id, self.photo_url, self.photo)
        if self.consumed_date is None:
            self.consumed_date = as_zone(self.recorded_at).date()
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
    protein: float = Field(default=0, ge=0, le=10000)
    fat: float = Field(default=0, ge=0, le=10000)
    carbs: float = Field(default=0, ge=0, le=10000)

    @field_validator("item_name", "amount_text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def name_required(self) -> "EntryCreate":
        if not self.item_name:
            raise ValueError("Название не может быть пустым")
        return self


class InboxPaste(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=2, max_length=200_000)


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    daily_calorie_target: int | None = Field(default=None, gt=0, le=20000)
    maintenance_calories: int | None = Field(default=None, gt=0, le=20000)
    daily_water_target_ml: int | None = Field(default=None, gt=0, le=20000)
    current_weight_kg: float | None = Field(default=None, gt=0, le=500)

    @model_validator(mode="after")
    def at_least_one(self) -> "SettingsPatch":
        values = (
            self.daily_calorie_target,
            self.maintenance_calories,
            self.daily_water_target_ml,
            self.current_weight_kg,
        )
        if all(value is None for value in values):
            raise ValueError("Нужно передать хотя бы одно поле")
        return self
