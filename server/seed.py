"""Invented example data, so that each part runs without the others."""

from server import demo_assets, seed_decisions, seed_examples, seed_history
from server.slices import suche_connect
from server.store import Store

URLS = {"FastJobs": "https://www.fastjobs.sg/", "University job board": "https://nus.edu.sg/cfg/", "MyCareersFuture": "https://www.mycareersfuture.gov.sg/"}


async def fill(store: Store) -> None:
    await suche_connect.connect_demo_company(store)
    await store.add("plans", dict(text="We expand food delivery in Singapore.", region="Singapore", start="2027-01-11"))
    sg = demo_assets.need_numbers("Singapore") or dict(required=9, available=6, reason="Around 44 shifts per week, one rider handles 5.")  # Flinkbox DB
    need = await store.add("needs", dict(region="Singapore", role="Food-Rider", required=sg["required"], available=sg["available"], start="2027-01-11", reason=sg["reason"]))
    people = [
        ("L. H.", "Rider, e-bike, 1 year of experience", "Singapore-Tanjong Pagar", "FastJobs", "Looks for evening shifts, 10 minutes from the city centre", "interviewed"),
        ("S. B.", "Student, part-time", "Singapore-Queenstown", "University job board", "Free on evenings and weekends, has a bike", "invited"),
        ("A. H.", "Former parcel courier", "Singapore-Bugis", "MyCareersFuture", "Knows the streets, looking for work", "found"),
    ]
    added = [await store.add("candidates", dict(name=n, role=r, region=g, source=q, source_url=URLS[q], why=w, stage=t, need_id=need["id"])) for n, r, g, q, w, t in people]
    await store.add("interviews", dict(
        candidate_id=added[0]["id"],
        status="done",
        interviewer_name="Tom",
        interviewer_voice="derek",
        started_at="2026-12-18T15:02:00Z",
        ended_at="2026-12-18T15:07:18Z",
        score=8,
        summary="Has delivered food in Singapore for a year, owns an e-bike and a phone, can work evenings and weekends. Licence shown on camera.",
        answers=[
            dict(question="Please introduce yourself in two or three sentences.", evidence="I am L. H., I live in Tanjong Pagar. I already deliver food in the evenings and I know the city centre well.", ok=True),
            dict(question="Do you have a driver's licence, or would you deliver by bike? If you have one, could you hold it up to the camera for a second?", evidence="Held a driving licence up to the camera. Also happy to ride the e-bike.", ok=True),
            dict(question="Have you worked in deliveries before, for example parcels, food or goods? Tell us briefly what you did.", evidence="One year of food delivery in Singapore, evenings and weekends.", ok=True),
            dict(question="Do you have your own bike or e-bike and a smartphone for the rider app?", evidence="Own e-bike and a smartphone. Showed the bike on camera.", ok=True),
            dict(question="Which days and hours could you work, especially evenings and weekends? And how well do you know the streets of Singapore?", evidence="Thursday to Sunday, 17:00 to 22:00. Knows Tanjong Pagar, Bugis and Marina Bay.", ok=True),
            dict(question="You arrive with an order, and the customer doesn't open the door or answer the phone. The food is getting cold. What do you do?", evidence="Call twice, wait the agreed minutes, then contact support and keep the food closed.", ok=True),
        ],
    ))
    await store.add("questionnaires", dict(
        role="Food delivery rider",
        intro="Hi, I'm {interviewer}, an AI interviewer from Findr. We're hiring food delivery riders in Singapore, flexible shifts, evenings and weekends. This takes about five minutes: six short questions, and you can use your camera.",
        questions=[
            "Please introduce yourself in two or three sentences.",
            "Do you have a driver's licence, or would you deliver by bike? If you have one, could you hold it up to the camera for a second?",
            "Have you worked in deliveries before, for example parcels, food or goods? Tell us briefly what you did.",
            "Do you have your own bike or e-bike and a smartphone for the rider app?",
            "Which days and hours could you work, especially evenings and weekends? And how well do you know the streets of Singapore?",
            "You arrive with an order, and the customer doesn't open the door or answer the phone. The food is getting cold. What do you do?",
        ],
        vision_hint="If you have your delivery bag or bike nearby, feel free to show it.",
    ))
    for agent, text, cost in [("auswertung", "Worked out the need for Singapore", 0.1), ("suche", "Found 3 people in Singapore", 0.4), ("gespraech", "Finished the interview with L. H.", 2)]:
        await store.add("activities", dict(agent=agent, text=text, cost_eur=cost))
    seed_examples.fill(store)
    seed_decisions.fill(store)
    await abroad(store)
    seed_history.fill(store)


# Weitere Märkte in Europa, gleiche Städte wie web/src/data/europe.ts. Alle Personen erfunden, nur Initialen.
MARKETS = [
    # Stadt, Land, Start, Bedarf, vorhanden, Aufträge/Woche, Grund, Leute (Initialen, Rolle, Bezirk, Quelle, Stufe)
    ("Vienna", "AT", "2027-01-18", 14, 9, 70, "Around 70 shifts per week across five districts, one rider handles 5.",
     [("M. K.", "Rider, cargo bike, 2 years", "Vienna-Favoriten", "willhaben", "interviewed"), ("J. P.", "Student, evenings", "Vienna-Alsergrund", "AMS", "invited")]),
    ("Munich", "DE", "2027-01-25", 12, 8, 60, "Oktoberfest-level weekend peaks, about 60 shifts per week.",
     [("T. W.", "Former parcel courier", "Munich-Schwabing", "StepStone", "invited"), ("A. S.", "E-bike rider, part-time", "Munich-Maxvorstadt", "Indeed", "found")]),
    ("Berlin", "DE", "2027-02-01", 20, 11, 100, "Largest German market, about 100 shifts per week, high churn.",
     [("K. B.", "Rider, own e-bike", "Berlin-Kreuzberg", "Indeed", "interviewed"), ("L. N.", "Student, weekends", "Berlin-Neukölln", "StepStone", "found"), ("D. Y.", "Car courier", "Berlin-Mitte", "Indeed", "found")]),
    ("Zurich", "CH", "2027-02-08", 8, 5, 40, "Smaller city, high order value, about 40 shifts per week.",
     [("R. M.", "Rider, 3 years experience", "Zurich-Kreis 4", "jobs.ch", "invited")]),
    ("Amsterdam", "NL", "2027-02-15", 16, 4, 80, "Launch market, everything by bike, about 80 shifts per week.",
     [("S. d. V.", "Bike courier", "Amsterdam-De Pijp", "Indeed", "found"), ("E. J.", "Student, evenings", "Amsterdam-Oost", "Indeed", "found")]),
    ("Milan", "IT", "2027-06-01", 15, 0, 75, "Planned market, about 75 shifts per week expected from the pilot.",
     [("G. R.", "Scooter rider", "Milan-Navigli", "InfoJobs", "found")]),
    ("Paris", "FR", "2027-09-01", 24, 0, 120, "Planned market, about 120 shifts per week in the first arrondissements.",
     [("C. M.", "Rider, e-bike", "Paris-11e", "Indeed", "found")]),
    ("London", "GB", "2027-01-25", 30, 0, 150, "Live market, zone 1 and 2.",
     [("O. T.", "Bike courier, 4 years", "London-Hackney", "Indeed", "found")]),
    ("New York", "US", "2027-01-25", 30, 0, 150, "Live market, our number 2 in the USA.",
     [("J. R.", "Bike messenger, 5 years", "New York-Brooklyn", "Indeed", "interviewed"), ("A. G.", "Student, evenings", "New York-Queens", "Indeed", "found")]),
]
SOURCES = {"willhaben": "https://www.willhaben.at/jobs/", "AMS": "https://jobs.ams.at/", "StepStone": "https://www.stepstone.de/",
           "Indeed": "https://www.indeed.com/", "jobs.ch": "https://www.jobs.ch/", "InfoJobs": "https://www.infojobs.it/"}


async def abroad(store: Store) -> None:
    for city, country, start, required, available, jobs, reason, people in MARKETS:
        if db := demo_assets.need_numbers(city):  # live Flinkbox market: numbers from demo/company.sqlite
            required, available, jobs, reason = db["required"], db["available"], db["jobs"], db["reason"]
        await store.add("forecasts", dict(region=city, role="Food-Rider", jobs_per_week=jobs, start=start, trend=f"{country}: {reason}"))
        need = await store.add("needs", dict(region=city, role="Food-Rider", required=required, available=available, start=start, reason=reason))
        for n, r, g, q, t in people:
            await store.add("candidates", dict(name=n, role=r, region=city, source=q, source_url=SOURCES[q], why=f"Lives in {g.split('-', 1)[1]}, fits the {city} shifts", stage=t, need_id=need["id"]))
        found = len(people)
        await store.add("activities", dict(agent="auswertung", text=f"Worked out the need for {city}", cost_eur=0.1))
        await store.add("activities", dict(agent="suche", text=f"Found {found} {'person' if found == 1 else 'people'} in {city}", cost_eur=round(0.15 * found, 2)))
