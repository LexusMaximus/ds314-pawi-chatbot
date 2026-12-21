"""Declare each callable tool once. Its schema also validates incoming arguments."""

import re
from dataclasses import dataclass
from typing import Callable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tools import eco, retrieval


@dataclass(frozen=True)
class Tool:
    description: str
    inputs: type[BaseModel]
    run: Callable

    def declaration(self, name):
        return {
            "name": name,
            "description": self.description,
            "parameters": self.inputs.model_json_schema(),
        }


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchInput(Strict):
    query: str = Field(min_length=2, max_length=200, description="Kid-friendly search words, e.g. 'why do typhoons happen'")


class EcoInput(Strict):
    walked_or_shared_ride_days: int = Field(ge=0, le=7, description="Days this week walking, biking, or sharing a ride")
    reused_bottle_or_bag_days: int = Field(ge=0, le=7, description="Days using a reusable bottle or bag")
    sorted_trash_days: int = Field(ge=0, le=7, description="Days sorting trash")
    lights_fans_off_days: int = Field(ge=0, le=7, description="Days turning off lights, fans, chargers")
    short_shower_or_tap_off_days: int = Field(ge=0, le=7, description="Days saving water")
    cared_for_plants_days: int = Field(ge=0, le=7, description="Days caring for plants")


class SafetyInput(Strict):
    hazard: Literal["typhoon", "flood", "heat"]
    has_pets: bool = False
    has_baby_or_elder: bool = False


class WeatherInput(Strict):
    city: str = Field(
        min_length=2,
        max_length=60,
        description="Philippine city or town, optionally with province, e.g. 'Cagayan de Oro' or 'San Fernando, Pampanga'",
    )


class QuizInput(Strict):
    topic: Literal["any", "basics", "weather", "nature", "actions"] = "any"
    level: int = Field(default=1, ge=1, le=2, description="1 for Grades 1-3, 2 for Grades 4-6")
    count: int = Field(default=3, ge=1, le=5)


class RememberInput(Strict):
    nickname: Optional[str] = Field(default=None, description="A short nickname only, never a full name")
    grade: Optional[Literal["1", "2", "3", "4", "5", "6"]] = None
    favorite_thing: Optional[str] = Field(default=None, description="A favorite animal or hobby")

    @field_validator("grade", mode="before")
    @classmethod
    def normalize_grade(cls, value):
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, int) and 1 <= value <= 6:
            return str(value)
        if isinstance(value, str):
            match = re.fullmatch(r"(?:grade\s*)?([1-6])", value.strip(), re.IGNORECASE)
            if match:
                return match.group(1)
        return value


def search_knowledge(query):
    passages = retrieval.search(query)
    if not passages:
        return {"status": "no_match", "detail": "No useful information found. Say you are not sure and suggest asking a teacher."}
    return {"status": "ok", "passages": passages}


TOOLS: dict[str, Tool] = {
    "search_knowledge": Tool(
        "Look up kid-level facts about climate, weather, typhoons, floods, heat, oceans, nature, waste, and eco habits.",
        SearchInput, search_knowledge),
    "calculate_eco_points": Tool(
        "Score the child's eco habits this week. Needs days (0-7) for each of the six habits; ask if missing.",
        EcoInput, eco.calculate_eco_points),
    "build_safety_checklist": Tool(
        "Make a go-bag or safety checklist for a typhoon, flood, or hot day.",
        SafetyInput, eco.build_safety_checklist),
    "check_weather": Tool(
        "Get today's weather and tomorrow's forecast for a Philippine city or town, with kid-safe tips.",
        WeatherInput, eco.check_weather),
    "get_quiz_questions": Tool(
        "Get climate quiz questions with answers for a topic and level (1 = Grades 1-3, 2 = Grades 4-6).",
        QuizInput, eco.get_quiz_questions),
    "remember_about_child": Tool(
        "Save the child's nickname, grade (1-6), or favorite animal/hobby for this chat. Never a full name or private info.",
        RememberInput, eco.remember_about_child),
}