import json
import urllib.request
from datetime import datetime

API_URL = "https://services.lotto-hessen.de/spielinformationen/gewinnzahlen/lotto"
LOTTO_JSON_PATH = "lotto.json"
STATS_STATE_PATH = "stats_state.json"


def fetch_data():
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    req = urllib.request.Request(API_URL, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as response:
        content = response.read().decode("utf-8")
        return json.loads(content)


def parse_date_safe(date_str: str):
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(date_str.strip(), fmt)
        except ValueError:
            continue
    return None


def default_day_state():
    return {
        "totalDraws": 0,
        "firstDate": "",
        "lastDate": "",
        "counts": {str(n): 0 for n in range(1, 50)},
        "drawsSinceLastSeen": {str(n): 0 for n in range(1, 50)},
        "longestOverdue": [],
        "mostFrequent": [],
        "leastFrequent": [],
    }


def load_json_safe(path: str, fallback: dict) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else fallback
    except Exception:
        return fallback


def recompute_top6(day_state: dict):
    counts = {str(n): int(day_state.get("counts", {}).get(str(n), 0)) for n in range(1, 50)}
    overdue = {
        str(n): int(day_state.get("drawsSinceLastSeen", {}).get(str(n), 0))
        for n in range(1, 50)
    }

    day_state["counts"] = counts
    day_state["drawsSinceLastSeen"] = overdue
    day_state["longestOverdue"] = sorted(
        range(1, 50), key=lambda n: (-overdue[str(n)], n)
    )[:6]
    day_state["mostFrequent"] = sorted(
        range(1, 50), key=lambda n: (-counts[str(n)], n)
    )[:6]
    day_state["leastFrequent"] = sorted(
        range(1, 50), key=lambda n: (counts[str(n)], n)
    )[:6]


def update_day_state(day_state: dict, date_str: str, numbers: list[int]):
    drawn_set = {n for n in numbers if 1 <= n <= 49}
    if len(drawn_set) != 6:
        return False

    # Deduplizierung anhand des letzten verarbeiteten Datums
    last_date_str = day_state.get("lastDate", "")
    new_dt = parse_date_safe(date_str)
    last_dt = parse_date_safe(last_date_str)

    if date_str == last_date_str:
        return False
    if new_dt and last_dt and new_dt <= last_dt:
        return False

    counts = {str(n): int(day_state.get("counts", {}).get(str(n), 0)) for n in range(1, 50)}
    overdue = {
        str(n): int(day_state.get("drawsSinceLastSeen", {}).get(str(n), 0))
        for n in range(1, 50)
    }

    for n in range(1, 50):
        key = str(n)
        if n in drawn_set:
            counts[key] += 1
            overdue[key] = 0
        else:
            overdue[key] += 1

    day_state["totalDraws"] = int(day_state.get("totalDraws", 0)) + 1
    if not day_state.get("firstDate"):
        day_state["firstDate"] = date_str
    day_state["lastDate"] = date_str
    day_state["counts"] = counts
    day_state["drawsSinceLastSeen"] = overdue
    recompute_top6(day_state)
    return True


def main():
    try:
        raw_data = fetch_data()
    except Exception as e:
        print(f"Fehler beim Laden der API: {e}")
        return

    lotto_data = load_json_safe(LOTTO_JSON_PATH, {"wednesday": [], "saturday": []})
    wednesday_draws = list(lotto_data.get("wednesday", []))
    saturday_draws = list(lotto_data.get("saturday", []))

    state_data = load_json_safe(
        STATS_STATE_PATH,
        {
            "updatedAt": "",
            "wednesday": default_day_state(),
            "saturday": default_day_state(),
        },
    )
    wed_state = state_data.get("wednesday") or default_day_state()
    sat_state = state_data.get("saturday") or default_day_state()

    items = raw_data if isinstance(raw_data, list) else [raw_data]
    any_state_updated = False

    for item in items:
        date_str = str(item.get("Datum") or item.get("date") or "").strip()
        raw_numbers = item.get("Zahl") or item.get("numbers") or []
        super_num = int(item.get("Superzahl") if "Superzahl" in item else item.get("superNumber", 0))
        draw_type = str(item.get("Ziehung") or item.get("day") or "").lower()

        try:
            numbers = sorted(int(x) for x in raw_numbers)
        except (TypeError, ValueError):
            continue

        if not date_str or len(numbers) != 6:
            continue

        draw_entry = {
            "date": date_str,
            "numbers": numbers,
            "superNumber": super_num,
        }

        if "mittwoch" in draw_type:
            if not any(d.get("date") == date_str for d in wednesday_draws):
                wednesday_draws.insert(0, draw_entry)
            if update_day_state(wed_state, date_str, numbers):
                any_state_updated = True
        elif "samstag" in draw_type:
            if not any(d.get("date") == date_str for d in saturday_draws):
                saturday_draws.insert(0, draw_entry)
            if update_day_state(sat_state, date_str, numbers):
                any_state_updated = True

    # Top-6-Listen auch dann konsistent halten, falls stats_state.json neu angelegt wurde
    recompute_top6(wed_state)
    recompute_top6(sat_state)

    if any_state_updated or not state_data.get("updatedAt"):
        state_data["updatedAt"] = datetime.utcnow().strftime("%Y-%m-%d")

    state_data["wednesday"] = wed_state
    state_data["saturday"] = sat_state

    with open(STATS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state_data, f, indent=2, ensure_ascii=False)

    lotto_output = {
        "wednesday": wednesday_draws[:3],
        "saturday": saturday_draws[:3],
        "stats": {
            "updatedAt": state_data["updatedAt"],
            "wednesday": {
                "longestOverdue": wed_state["longestOverdue"],
                "mostFrequent": wed_state["mostFrequent"],
                "leastFrequent": wed_state["leastFrequent"],
            },
            "saturday": {
                "longestOverdue": sat_state["longestOverdue"],
                "mostFrequent": sat_state["mostFrequent"],
                "leastFrequent": sat_state["leastFrequent"],
            },
        },
    }

    with open(LOTTO_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(lotto_output, f, indent=2, ensure_ascii=False)

    print("lotto.json und stats_state.json erfolgreich aktualisiert.")


if __name__ == "__main__":
    main()