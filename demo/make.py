"""Builds the Flinkbox demo business: company.sqlite and staff.csv (inbox.json is hand-written). Deterministic (fixed seed).

Run: python demo/make.py

Flinkbox is a made-up international food delivery company (HQ Vienna) with live markets in Vienna, Berlin, London, New York and, new in Asia, Singapore. The data has these patterns built in, and the
insights agent (server/slices/suche_insights.py) must find every one of them:
- trend: Tanjong Pagar and Bugis (Singapore) +18 % orders since 1 October 2026
- weather: rainy days +5 % orders
- peak_hours: Friday and Saturday evenings (18-21) are the busiest hours
- seasonality: Christmas peak from late November
- coverage_gap: Tanjong Pagar, Bugis (Singapore) and Favoriten (Vienna) leave many evening shifts unfilled; Berlin has overcapacity
- source_quality / churn: riders from "Instagram Ads" leave within 30 days in 31 % of cases, "University job board" only 8 %
- partner_gap: Orchard (Singapore) has many restaurants but few partners, so deliveries there take long
"""

import csv
import json
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "company.sqlite"
START = date(2026, 6, 15)  # Monday, 26 weeks up to Sunday 13 December 2026
DAYS = 26 * 7
TREND_FROM = date(2026, 10, 1)
CITIES = {
    "Singapore": {"Marina Bay": 1.0, "Tanjong Pagar": 1.1, "Bugis": 1.0, "Jurong East": 0.8, "Tampines": 0.9, "Orchard": 0.8, "Woodlands": 0.5, "Punggol": 0.4},
    "Vienna": {"Neubau": 1.2, "Leopoldstadt": 1.3, "Favoriten": 1.4, "Margareten": 1.0, "Ottakring": 1.0, "Wieden": 0.9},
    "Berlin": {"Mitte": 0.7, "Kreuzberg": 0.6, "Neukölln": 0.4, "Prenzlauer Berg": 0.3},
    "London": {"Camden": 1.1, "Hackney": 1.0, "Shoreditch": 1.2, "Brixton": 0.9},
    "New York": {"Manhattan": 1.4, "Brooklyn": 1.2, "Queens": 0.9, "Bronx": 0.6},
}
UNDERSERVED = {("Singapore", "Tanjong Pagar"), ("Singapore", "Bugis"), ("Vienna", "Favoriten")}
HOURS = {11: 0.5, 12: 1.0, 13: 0.8, 14: 0.35, 15: 0.25, 16: 0.3, 17: 0.55, 18: 1.0, 19: 1.25, 20: 1.1, 21: 0.7, 22: 0.35}
WEEKDAY = [0.85, 0.85, 0.9, 0.95, 1.1, 1.15, 1.0]  # Mon..Sun
FIRST = ["Lukas", "Anna", "Jonas", "Lena", "Mehmet", "Sara", "David", "Fatima", "Tobias", "Nina", "Arjun", "Hana", "Omar", "Eva", "Felix", "Leonie",
         "Yusuf", "Marie", "Elias", "Sophie", "Amir", "Laura", "Paul", "Selin", "Noah", "Julia", "Milan", "Emma", "Ivan", "Clara"]
LAST = ["Huber", "Gruber", "Wagner", "Bauer", "Pichler", "Steiner", "Moser", "Mayer", "Hofer", "Leitner", "Yilmaz", "Kovac", "Novak", "Berger",
        "Fuchs", "Eder", "Schmid", "Winkler", "Weber", "Haas", "Demir", "Horvat", "Lang", "Brunner"]
# source: (hires, early leavers within 30 days)  -> Instagram 31 %, university 8 %
SOURCES = {"Instagram Ads": (29, 9), "University job board": (25, 2), "Referral": (24, 3), "JobStreet": (22, 4), "MyCareersFuture": (20, 5)}


def weather(rng: random.Random, day: date, city: str) -> tuple[float, float, str]:
    month_temp = {6: 22, 7: 25, 8: 24, 9: 18, 10: 12, 11: 6, 12: 2}[day.month]
    if city == "Singapore":
        month_temp = 28
    temp = round(month_temp + rng.uniform(-4, 4) + (1.5 if city == "Vienna" else 0), 1)
    rain = rng.random() < (0.32 if day.month >= 10 else 0.25)
    mm = round(rng.uniform(1.5, 14), 1) if rain else 0.0
    cond = ("snow" if temp < 1 else "rain") if rain else rng.choice(["sunny", "cloudy", "cloudy"])
    return mm, temp, cond


def main() -> None:
    rng = random.Random(20261218)
    OUT.unlink(missing_ok=True)
    db = sqlite3.connect(OUT)
    db.executescript("""
    create table weather (day text, city text, rain_mm real, temp_c real, condition text, primary key (day, city));
    create table orders (day text, weekday integer, hour integer, city text, district text, orders integer, cancelled integer,
                         avg_delivery_min real, avg_value_eur real);
    create table shifts (day text, city text, district text, slot text, needed integer, filled integer, unfilled integer);
    create table riders (id integer primary key, name text, email text, city text, district text, vehicle text, source text,
                         hired_at text, left_at text, left_reason text, status text, hours_per_week real);
    create table applications (id integer primary key, created_at text, city text, source text, status text, rider_id integer);
    create table ratings (id integer primary key, day text, city text, district text, rider_id integer, stars integer, comment text);
    create table restaurants (id integer primary key, name text, city text, district text, cuisine text, status text, platform text, rating real);
    create index orders_day on orders (day);
    """)

    # weather
    wx = {}
    for d in range(DAYS):
        day = START + timedelta(days=d)
        for city in CITIES:
            wx[(day, city)] = weather(rng, day, city)
            db.execute("insert into weather values (?,?,?,?,?)", (day.isoformat(), city, *wx[(day, city)]))

    # orders, aggregated per day, hour and district
    city_scale = {"Singapore": 9.0, "Vienna": 13.0, "Berlin": 4.0, "London": 11.0, "New York": 15.0}
    rows = []
    for d in range(DAYS):
        day = START + timedelta(days=d)
        wd = day.weekday()
        season = 0.9 + 0.1 * d / DAYS  # slow growth into winter
        if day >= date(2026, 11, 23):
            season *= 1.0 + 0.22 * min(1.0, (day - date(2026, 11, 23)).days / 14)  # Christmas peak
        for city, districts in CITIES.items():
            rain = wx[(day, city)][0] > 0
            for district, w in districts.items():
                trend = 1.18 if (city, district) in {("Singapore", "Tanjong Pagar"), ("Singapore", "Bugis")} and day >= TREND_FROM else 1.0
                for hour, h in HOURS.items():
                    peak = 1.4 if wd in (4, 5) and 18 <= hour <= 21 else 1.0
                    mean = city_scale[city] * w * h * WEEKDAY[wd] * season * trend * peak * (1.05 if rain else 1.0)
                    n = max(0, round(mean * rng.uniform(0.94, 1.06)))
                    slow = (city, district) in UNDERSERVED and day >= TREND_FROM and hour >= 17
                    deliv = rng.uniform(24, 30) + (11 if slow else 0) + (14 if district == "Orchard" else 0) + (3 if rain else 0)
                    if city == "Berlin":
                        deliv -= 4
                    canc = round(n * (0.09 if slow or district == "Orchard" else 0.03) * rng.uniform(0.6, 1.4))
                    rows.append((day.isoformat(), wd, hour, city, district, n, canc, round(deliv, 1), round(rng.uniform(19, 31), 2)))
    db.executemany("insert into orders values (?,?,?,?,?,?,?,?,?)", rows)

    # shifts per district: Berlin overstaffed, underserved districts short in the evening
    for d in range(DAYS):
        day = START + timedelta(days=d)
        for city, districts in CITIES.items():
            for district, w in districts.items():
                for slot, base in (("lunch", 2.0), ("evening", 3.2)):
                    peak = 1.3 if day.weekday() in (4, 5) and slot == "evening" else 1.0
                    needed = max(1, round(base * w * city_scale[city] / 9 * peak))
                    if city == "Berlin":
                        filled = needed + (1 if rng.random() < 0.3 else 0)
                    elif (city, district) in UNDERSERVED and slot == "evening" and day >= TREND_FROM:
                        filled = round(needed * rng.uniform(0.55, 0.72))
                    else:
                        filled = min(needed, round(needed * rng.uniform(0.88, 1.0)))
                    db.execute("insert into shifts values (?,?,?,?,?,?,?)", (day.isoformat(), city, district, slot, needed, filled, max(0, needed - filled)))

    # riders: exact early-churn shares per source
    riders, rid = [], 0
    for source, (hires, early) in SOURCES.items():
        for i in range(hires):
            rid += 1
            city = rng.choices(list(CITIES), [55, 50, 15, 40, 60])[0]
            district = rng.choice(list(CITIES[city]))
            hired = START + timedelta(days=rng.randint(0, DAYS - 40))
            if i < early:
                left = hired + timedelta(days=rng.randint(5, 28))
                reason = rng.choice(["expected more money", "shifts too late", "found other job", "no-show, contract ended", "too cold"])
            elif rng.random() < 0.12:
                left = hired + timedelta(days=rng.randint(45, 120))
                reason = rng.choice(["moved away", "studies", "found other job"])
                if left > START + timedelta(days=DAYS - 1):
                    left, reason = None, ""
            else:
                left, reason = None, ""
            first, last = rng.choice(FIRST), rng.choice(LAST)
            email = f"{first.lower()}.{last.lower()}{rid}@example.com"
            riders.append((rid, f"{first} {last}", email, city, district, rng.choice(["bike", "e-bike", "e-bike", "scooter"]), source,
                           hired.isoformat(), left.isoformat() if left else None, reason, "left" if left else "active", round(rng.uniform(8, 30), 1)))
    db.executemany("insert into riders values (?,?,?,?,?,?,?,?,?,?,?,?)", riders)

    # applications: hires plus rejected / no-shows / withdrawn
    aid = 0
    for r in riders:
        aid += 1
        db.execute("insert into applications values (?,?,?,?,?,?)", (aid, (date.fromisoformat(r[7]) - timedelta(days=rng.randint(4, 15))).isoformat(), r[3], r[6], "hired", r[0]))
    for source, n in (("Instagram Ads", 120), ("University job board", 45), ("Referral", 30), ("JobStreet", 60), ("MyCareersFuture", 70)):
        for _ in range(n):
            aid += 1
            status = rng.choices(["rejected", "no_show", "withdrawn"], [5, 3 if source == "Instagram Ads" else 1, 2])[0]
            db.execute("insert into applications values (?,?,?,?,?,?)", (aid, (START + timedelta(days=rng.randint(0, DAYS - 1))).isoformat(),
                                                                          rng.choice(list(CITIES)), source, status, None))

    # ratings: late deliveries rate lower
    for i in range(1, 2501):
        r = rng.choice(riders)
        day = START + timedelta(days=rng.randint(0, DAYS - 1))
        late = (r[3], r[4]) in UNDERSERVED or r[4] == "Orchard"
        stars = rng.choices([5, 4, 3, 2, 1], [35, 25, 18, 12, 10] if late else [58, 26, 9, 4, 3])[0]
        db.execute("insert into ratings values (?,?,?,?,?,?,?)", (i, day.isoformat(), r[3], r[4], r[0], stars, "late, food cold" if stars <= 2 else ""))

    # restaurants: Orchard has many restaurants but few partners
    cuisines = ["pizza", "burger", "asian", "kebab", "bowls", "indian", "austrian", "sushi", "vegan", "thai"]
    words = ["Bella", "Golden", "Little", "Green", "Spicy", "Corner", "Happy", "Urban", "Royal", "Mama"]
    kinds = ["Kitchen", "Grill", "House", "Bistro", "Garden", "Box", "Bowl", "Stube", "Express", "Bar"]
    rest_id = 0
    for city, districts in CITIES.items():
        for district, w in districts.items():
            count = 14 if district == "Orchard" else max(4, round(8 * w))
            for i in range(count):
                rest_id += 1
                if district == "Orchard":
                    status = "partner" if i < 2 else rng.choice(["not_partner", "not_partner", "other_platform"])
                else:
                    status = "partner" if i < round(count * 0.6) else rng.choice(["not_partner", "other_platform"])
                platform = {"partner": "Flinkbox", "not_partner": "own delivery or none", "other_platform": "competitor app"}[status]
                db.execute("insert into restaurants values (?,?,?,?,?,?,?,?)", (rest_id, f"{rng.choice(words)} {rng.choice(kinds)} {district}", city, district,
                                                                              rng.choice(cuisines), status, platform, round(rng.uniform(3.6, 4.9), 1)))
    db.commit()
    db.execute("vacuum")
    db.close()

    # staff list for the staff check (current and former riders)
    site = HERE
    with (site / "staff.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "email", "phone", "city", "role", "status", "left_at", "left_reason", "rehire_ok", "company"])
        for r in riders:
            w.writerow([r[1], r[2], f"+43 660 {100000 + r[0] * 7919 % 900000}", r[3], "Food rider", r[10], r[8] or "", r[9],
                        "" if not r[8] else ("no" if "no-show" in r[9] else "yes"), "Flinkbox"])
    print(OUT, f"{OUT.stat().st_size // 1024} KB", len(rows), "order rows", len(riders), "riders", rest_id, "restaurants")


if __name__ == "__main__":
    main()
