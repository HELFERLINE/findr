from dataclasses import replace
from datetime import date, timedelta
from itertools import product

from server.slices.auswertung_rechnen import Assumptions, Channel, cheapest, choose, forecast, missing, ways

CHEAP = Channel("cheap", "Langsam", 0, 50, 1, 0, 0.5)
FAST = Channel("fast", "Schnell", 100, 200, 4, 0, 0.5)


def test_flat_orders_stay_flat_and_a_new_contract_adds_from_its_start():
    history = [(date(2026, 9, 7) + timedelta(weeks=w), 20) for w in range(12)]
    a = Assumptions(start=date(2027, 1, 4), demand_extra=10)
    points = forecast(history, a)["points"]
    assert {round(p["jobs"], 6) for p in points if p["week"] < a.start} == {20}
    assert {round(p["jobs"], 6) for p in points if p["week"] >= a.start} == {30}


def test_missing_rounds_people_up_and_never_goes_below_zero():
    assert missing(40, Assumptions(available=1)) == (6, 5)
    assert missing(7, Assumptions(available=3)) == (1, 0)


def test_cheapest_matches_trying_every_split():
    for count, week in product(range(1, 6), range(1, 13)):
        costs = [
            (100 if f else 0) + c * 100 + f * 400
            for c, f in product(range(count + 1), repeat=2)
            if c + f == count and c <= week // 2 and f <= week * 2
        ]
        plan = cheapest(count, week, (CHEAP, FAST))
        assert (plan and plan.cost_eur) == (min(costs) if costs else None), (count, week)


def test_waiting_longer_is_only_offered_when_it_is_cheaper():
    found = ways(5, 4, replace(Assumptions(), channels=(CHEAP, FAST)))
    assert all(a.weeks < b.weeks and a.cost_eur > b.cost_eur for a, b in zip(found, found[1:]))
    assert all((p.lost_eur > 0) == (p.weeks > 4) for p in found)


def test_the_recommendation_weighs_lost_income_against_cost():
    plans = lambda margin: dict(choose(ways(5, 1, Assumptions(margin_per_job=margin, channels=(CHEAP, FAST)))))
    assert plans(0)["Recommended"].weeks > plans(1000)["Recommended"].weeks


def test_good_interviews_make_a_channel_cheaper_per_hire():
    assert CHEAP.learned(6, 6).eur_per_hire < CHEAP.eur_per_hire < CHEAP.learned(6, 0).eur_per_hire
