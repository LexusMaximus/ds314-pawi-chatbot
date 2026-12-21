"""Kid-friendly tools: eco points, safety checklist, weather, quiz, and profile memory."""

import json
import random
import re
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

QUIZ_FILE = Path(__file__).resolve().parent.parent / "knowledge" / "quiz_bank.json"

HABITS = {
    "walked_or_shared_ride_days": "walking, biking, or sharing a ride (with a grown-up's OK)",
    "reused_bottle_or_bag_days": "using a reusable bottle or bag",
    "sorted_trash_days": "sorting trash into the right bins",
    "lights_fans_off_days": "turning off lights, fans, and chargers",
    "short_shower_or_tap_off_days": "saving water (short showers, tap off)",
    "cared_for_plants_days": "watering or caring for plants",
}
HABIT_TIPS = {
    "walked_or_shared_ride_days": "Try walking or sharing a ride one more day, if a grown-up says it is safe.",
    "reused_bottle_or_bag_days": "Keep a reusable bottle in your school bag so it is easy to remember.",
    "sorted_trash_days": "Ask your teacher which bins your school uses, then try sorting at home too.",
    "lights_fans_off_days": "Make a little sticker by the switch that says 'Off when I leave!'",
    "short_shower_or_tap_off_days": "Turn off the tap while brushing your teeth, it saves lots of water.",
    "cared_for_plants_days": "Plant a seed in a small pot and water it a little each day.",
}


def calculate_eco_points(walked_or_shared_ride_days, reused_bottle_or_bag_days, sorted_trash_days,
                         lights_fans_off_days, short_shower_or_tap_off_days, cared_for_plants_days):
    values = {
        "walked_or_shared_ride_days": walked_or_shared_ride_days,
        "reused_bottle_or_bag_days": reused_bottle_or_bag_days,
        "sorted_trash_days": sorted_trash_days,
        "lights_fans_off_days": lights_fans_off_days,
        "short_shower_or_tap_off_days": short_shower_or_tap_off_days,
        "cared_for_plants_days": cared_for_plants_days,
    }
    total = sum(values.values())
    maximum = 7 * len(values)
    if total >= 32:
        level = "Super Pawikan Hero"
    elif total >= 20:
        level = "Green Helper"
    elif total >= 8:
        level = "Eco Explorer"
    else:
        level = "Seedling (just getting started!)"

    max_val = max(values.values())
    min_val = min(values.values())
    strongest_keys = [key for key, val in values.items() if val == max_val]
    weakest_keys = [key for key, val in values.items() if val == min_val]

    if total == 0:
        strongest_habit = "none yet (this week is a fresh start!)"
        next_challenge = "Pick just one easy habit to try once this week, like turning off a light when you leave the room!"
    elif total == maximum:
        strongest_habit = "all six habits (7 days each!)"
        next_challenge = "You did every habit all 7 days! Keep going and teach a friend or family member your favorite habit."
    else:
        if max_val == min_val:
            strongest_habit = f"all six habits tied at {max_val} days each"
        elif len(strongest_keys) == 1:
            strongest_habit = HABITS[strongest_keys[0]]
        elif len(strongest_keys) <= 3:
            strongest_habit = ", ".join(HABITS[key] for key in strongest_keys)
        else:
            strongest_habit = f"{len(strongest_keys)} habits tied at {max_val} days each"
        next_challenge = HABIT_TIPS[weakest_keys[0]]

    return {
        "status": "ok",
        "eco_points": total,
        "out_of": maximum,
        "level": level,
        "strongest_habit": strongest_habit,
        "next_challenge": next_challenge,
        "note": "Always celebrate effort. Never make the child feel bad about a low score.",
    }


def build_safety_checklist(hazard, has_pets=False, has_baby_or_elder=False):
    base = {
        "typhoon": [
            "Drinking water and ready-to-eat food", "Flashlight and extra batteries", "Whistle",
            "First-aid kit", "Power bank and a charged phone", "Important papers in a waterproof bag",
            "Clothes, towel, and a raincoat", "Family meeting place and evacuation center plan",
        ],
        "flood": [
            "Go-bag ready on a high shelf", "Drinking water and snacks", "Flashlight and batteries",
            "Important papers in a waterproof bag", "Rubber boots (but never walk in deep or fast water)",
            "Know the way to higher ground and the evacuation center",
        ],
        "heat": [
            "Water bottle to refill often", "Hat or umbrella", "Light, loose clothes",
            "A shady place to rest", "Tell a grown-up if you feel dizzy, sick, or have a headache",
        ],
    }
    if hazard not in base:
        return {"status": "error", "detail": "Please choose typhoon, flood, or heat."}
    items = list(base[hazard])
    if has_pets:
        items.append("Pet food, water, and a leash or carrier")
    if has_baby_or_elder:
        items.append("Extra supplies and medicine for the baby or the older family member (grown-up packs this)")
    return {
        "status": "ok",
        "hazard": hazard,
        "checklist": items,
        "reminder": "Ask a grown-up to help prepare and check this list. Follow your family, school, and barangay announcements.",
    }


WEATHER_CODES = {
    0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    80: "rain showers", 81: "rain showers", 82: "strong rain showers", 95: "thunderstorm",
    96: "thunderstorm with hail", 99: "thunderstorm with hail",
}

CITY_ALIASES = {
    "cdo": "Cagayan de Oro",
    "cdeo": "Cagayan de Oro",
    "cdoc": "Cagayan de Oro",
    "cdo city": "Cagayan de Oro",
    "cdo cagayan de oro": "Cagayan de Oro",
    "cagayan de oro cdo": "Cagayan de Oro",
    "cagayan de oro city": "Cagayan de Oro",
}


def _normalize_city(city):
    raw = re.sub(r"\s+", " ", re.sub(r"[^\w\s.,-]", "", str(city or ""))).strip()[:60]
    key = raw.lower().rstrip("., ")
    if key in CITY_ALIASES:
        return CITY_ALIASES[key]
    if re.match(r"^(?:cdo|cdeo|cdoc)(?:\s+city)?\s*(?:,|\bcagayan de oro\b)", key):
        return "Cagayan de Oro"
    return raw


def _at(seq, index):
    if isinstance(seq, list) and 0 <= index < len(seq):
        return seq[index]
    return None


def _max_num(*values):
    nums = [val for val in values if isinstance(val, (int, float))]
    return max(nums) if nums else None


def check_weather(city):
    city = _normalize_city(city)
    if len(city) < 2:
        return {"status": "error", "detail": "Please give a Philippine city or town name (at least 2 letters)."}
    try:
        geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode({
            "name": city,
            "count": 1,
            "countryCode": "PH",
        })
        with urlopen(geo_url, timeout=8) as geo_resp:
            found = json.load(geo_resp).get("results")
        if not found:
            return {"status": "not_found", "detail": f"Could not find '{city}' in the Philippines."}
        place = found[0]
        if place.get("country_code") and place["country_code"] != "PH":
            return {"status": "not_found", "detail": f"Could not find '{city}' in the Philippines."}

        forecast_url = "https://api.open-meteo.com/v1/forecast?" + urlencode({
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "timezone": "auto",
            "current": "temperature_2m,apparent_temperature,weather_code",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,apparent_temperature_max,precipitation_probability_max",
            "forecast_days": 2,
        })
        with urlopen(forecast_url, timeout=8) as forecast_resp:
            data = json.load(forecast_resp)
    except (URLError, TimeoutError, ValueError, KeyError, OSError):
        return {"status": "error", "detail": "The weather service could not be reached right now."}

    name = (place.get("name") or city).strip()
    admin1 = (place.get("admin1") or "").strip()
    place_label = f"{name}, {admin1}" if admin1 and admin1.lower() != name.lower() else name

    current = data.get("current") or {}
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    daily_codes = daily.get("weather_code") or []
    highs = daily.get("temperature_2m_max") or []
    lows = daily.get("temperature_2m_min") or []
    feels_highs = daily.get("apparent_temperature_max") or []
    rain_probs = daily.get("precipitation_probability_max") or []

    today_feels = current.get("apparent_temperature")
    today_feels_high = _at(feels_highs, 0)
    today_rain = _at(rain_probs, 0)
    today = {
        "date": _at(dates, 0),
        "conditions": WEATHER_CODES.get(current.get("weather_code"), "unknown"),
        "temperature_c": current.get("temperature_2m"),
        "feels_like_c": today_feels,
        "high_c": _at(highs, 0),
        "low_c": _at(lows, 0),
        "feels_like_high_c": today_feels_high,
        "chance_of_rain_percent": today_rain,
    }

    tips = []
    peak_today_feels = _max_num(today_feels, today_feels_high)
    if peak_today_feels is not None and peak_today_feels >= 38:
        tips.append("Today: It feels very hot. Drink water, stay in the shade, and rest often.")
    if isinstance(today_rain, (int, float)) and today_rain >= 60:
        tips.append("Today: Rain is likely. Bring an umbrella or raincoat, and stay away from floodwater.")

    result = {
        "status": "ok",
        "place": place_label,
        "today": today,
    }

    if len(dates) >= 2:
        tomorrow_feels_high = _at(feels_highs, 1)
        tomorrow_rain = _at(rain_probs, 1)
        result["tomorrow"] = {
            "date": _at(dates, 1),
            "conditions": WEATHER_CODES.get(_at(daily_codes, 1), "unknown"),
            "high_c": _at(highs, 1),
            "low_c": _at(lows, 1),
            "feels_like_high_c": tomorrow_feels_high,
            "chance_of_rain_percent": tomorrow_rain,
        }
        if isinstance(tomorrow_feels_high, (int, float)) and tomorrow_feels_high >= 38:
            tips.append("Tomorrow: It may feel very hot. Plan water breaks and shade time.")
        if isinstance(tomorrow_rain, (int, float)) and tomorrow_rain >= 60:
            tips.append("Tomorrow: Rain is likely. Keep an umbrella or raincoat ready.")

    result["tips"] = tips
    result["note"] = "For official warnings, ask a grown-up to check PAGASA. Forecast data from Open-Meteo (CC BY 4.0)."
    return result


def get_quiz_questions(topic="any", level=1, count=3):
    try:
        bank = json.loads(QUIZ_FILE.read_text(encoding="utf-8"))
        if not isinstance(bank, list):
            raise ValueError("Quiz bank must be a JSON list.")
    except (OSError, ValueError):
        return {"status": "error", "detail": "The quiz bank could not be loaded right now."}

    topic = str(topic or "any").strip().lower()
    in_topic = [q for q in bank if topic == "any" or q.get("topic") == topic]
    if not in_topic:
        return {"status": "not_found", "detail": "No quiz questions for that topic."}

    # Prefer the requested reading level first, then top up from other levels in the same topic.
    primary = [q for q in in_topic if q.get("level") == level]
    other_levels = [q for q in in_topic if q.get("level") != level]

    picked = random.sample(primary, min(count, len(primary)))
    used_other_levels = False
    needed = count - len(picked)
    if needed > 0 and other_levels:
        picked.extend(random.sample(other_levels, min(needed, len(other_levels))))
        used_other_levels = True

    numbered = [{**q, "number": i} for i, q in enumerate(picked, start=1)]
    result = {
        "status": "ok",
        "requested_count": count,
        "returned_count": len(numbered),
        "questions": numbered,
        "how_to_use": (
            f"Ask ONLY Question 1 of {len(numbered)} first, preserving exact option order labeled A), B), C)... "
            "Wait for the child's reply and never invent extra quiz questions."
        ),
    }
    if len(numbered) < count or used_other_levels:
        notes = []
        if len(numbered) < count:
            notes.append(f"Only {len(numbered)} question(s) are available for this topic.")
        if used_other_levels:
            notes.append(
                "Used available question(s) from another difficulty level for this topic "
                "to reach the requested count."
            )
        result["note"] = " ".join(notes)
    return result


def remember_about_child(nickname=None, grade=None, favorite_thing=None):
    saved = {}
    if nickname is not None:
        clean = re.sub(r"\s+", " ", str(nickname)).strip()
        if clean:
            if re.search(r"[\d@]", clean) or len(clean) > 20:
                return {"status": "error", "detail": "Only a short nickname without numbers or symbols can be kept."}
            saved["nickname"] = clean
    if grade is not None:
        if isinstance(grade, bool):
            return {"status": "error", "detail": "Grade must be between 1 and 6."}
        match = re.fullmatch(r"(?:grade\s*)?([1-6])", str(grade).strip(), re.IGNORECASE)
        if not match:
            return {"status": "error", "detail": "Grade must be between 1 and 6."}
        saved["grade"] = match.group(1)
    if favorite_thing is not None:
        clean = re.sub(r"\s+", " ", re.sub(r"[\d@]", "", str(favorite_thing))).strip()[:30]
        if clean:
            saved["favorite_thing"] = clean
    if not saved:
        return {
            "status": "error",
            "detail": "Nothing valid to remember. Share a short nickname, grade (1-6), or favorite animal/hobby without numbers or symbols.",
        }
    return {"status": "ok", "saved": saved}