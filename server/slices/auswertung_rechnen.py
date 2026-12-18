"""The arithmetic: from orders and assumptions to forecast, missing people, ways with cost and time, recommendation.

Plain calculation, no model and no store. Every number in a proposal to management comes from here.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from itertools import combinations

TREND_WEEKS = 12
DAMPING = 0.9  # ein Trend setzt sich jede Woche etwas schwächer fort
HORIZON = 26
MAX_LATE = 8  # später als so viele Wochen nach dem Start schlägt niemand etwas vor
PASS_SCORE = 7
MIN_TALKS = 3  # ohne so viele fertige Gespräche gilt ein Kanal nicht als besser
CLEARLY = 0.7  # „deutlich günstiger“: höchstens dieser Anteil der Kosten pro Einstellung
PRIOR_WEIGHT = 6  # so viele gedachte Gespräche wiegt die Annahme, bevor echte sie verschieben


@dataclass(frozen=True)
class Channel:
    """Ein Weg zu Leuten. Kosten gelten pro Gespräch, `pass_rate` macht daraus Kosten pro Einstellung."""

    key: str
    name: str
    fixed_eur: float
    eur_per_talk: float
    talks_per_week: float
    lead_weeks: int
    pass_rate: float
    talks: int = 0
    passed: int = 0
    assumed_rate: float = 0

    def learned(self, talks: int, passed: int) -> "Channel":
        rate = (self.pass_rate * PRIOR_WEIGHT + passed) / (PRIOR_WEIGHT + talks)
        return replace(self, pass_rate=rate, talks=talks, passed=passed, assumed_rate=self.pass_rate)

    @property
    def eur_per_hire(self) -> float:
        return self.eur_per_talk / self.pass_rate

    @property
    def assumed_eur_per_hire(self) -> float:
        return self.eur_per_talk / (self.assumed_rate or self.pass_rate)

    def hires_by(self, week: int) -> int:
        return max(0, math.floor(self.talks_per_week * self.pass_rate * (week - self.lead_weeks) + 1e-9))


@dataclass(frozen=True)
class Assumptions:
    """Woran gedreht werden kann. Eingaben des Managements ändern genau diese Werte."""

    jobs_per_person: float = 7
    margin_per_job: float = 60
    start: date = date(2027, 2, 1)
    available: int = 1
    demand_factor: float = 1.0
    demand_extra: float = 0
    wanted: int = 0  # so viele neue Leute will das Management, auch wenn der Trend weniger erklärt
    channels: tuple[Channel, ...] = (
        Channel("ansprache", "Direct outreach", 0, 35, 1.6, 2, 0.25),
        Channel("jobboerse", "Job board ad (JobStreet)", 450, 45, 4, 2, 0.25),
        Channel("social", "Social media ads", 250, 60, 5, 1, 0.15),
        Channel("empfehlung", "Team referral", 0, 250, 0.6, 1, 0.5),
        Channel("vermittler", "Recruitment agency", 0, 1800, 2, 1, 0.6),
    )


@dataclass(frozen=True)
class Plan:
    weeks: int
    cost_eur: int
    hires: dict[str, int] = field(default_factory=dict)
    lost_eur: int = 0

    @property
    def total_eur(self) -> int:
        return self.cost_eur + self.lost_eur


def forecast(history: list[tuple[date, float]], a: Assumptions, usual: Callable[[date], float] = lambda week: 1) -> dict:
    """Gedämpfter linearer Trend der letzten Wochen, dazu die Änderungen aus den Eingaben.

    `usual` ist der Faktor, den Feiertage, Events und dergleichen einer Woche geben. Er wird aus den vergangenen Wochen
    herausgerechnet, bevor der Trend entsteht, und kommt nur in seinen Wochen wieder dazu. So zählt nichts doppelt.
    """
    recent = sorted(history)[-TREND_WEEKS:]
    n = len(recent)
    xs, ys = range(n), [v / usual(week) for week, v in recent]
    mx, my = (n - 1) / 2, sum(ys) / n
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sum((x - mx) ** 2 for x in xs) or 1)
    level = my + slope * (n - 1 - mx)
    spread = math.sqrt(sum((y - (my + slope * (x - mx))) ** 2 for x, y in zip(xs, ys)) / max(1, n - 2))
    last, points = recent[-1][0], []
    weeks = max(HORIZON, (a.start - last).days // 7 + HORIZON)
    for w in range(1, weeks + 1):
        day = last + timedelta(weeks=w)
        base = max(0, level + slope * sum(DAMPING**k for k in range(1, w + 1))) * usual(day)
        changed = base * a.demand_factor + a.demand_extra if day >= a.start else base
        points.append(dict(week=day, base=base, jobs=changed, margin=1.28 * spread * math.sqrt(1 + w / n)))
    at_start = next(p for p in points if p["week"] >= a.start)
    return dict(points=points, slope=slope, at_start=at_start)


def missing(jobs: float, a: Assumptions, hired: int = 0) -> tuple[int, int]:
    required = math.ceil(jobs / a.jobs_per_person - 1e-9)
    if a.wanted:
        required = max(required, a.available - hired + a.wanted)
    return required, max(0, required - a.available)


def cheapest(count: int, week: int, channels: tuple[Channel, ...]) -> Plan | None:
    """Der günstigste Mix, der bis zu dieser Woche genug Leute bringt. Prüft jede Kombination."""
    best = None
    for size in range(1, len(channels) + 1):
        for mix in combinations(channels, size):
            left, cost, hires = count, sum(c.fixed_eur for c in mix), {}
            for c in sorted(mix, key=lambda c: c.eur_per_hire):
                take = min(left, c.hires_by(week))
                if take:
                    hires[c.key], cost, left = take, cost + take * c.eur_per_hire, left - take
            if left == 0 and (best is None or cost < best.cost_eur):
                best = Plan(week, round(cost / 10) * 10, hires)
    return best


def ways(count: int, weeks_to_start: int, a: Assumptions) -> list[Plan]:
    """Alle Wege, die kein anderer zugleich in Preis und Dauer schlägt. `lost_eur` ist der Ertrag, der nach dem Start entgeht."""
    if count == 0:
        return []
    found: list[Plan] = []
    for week in range(1, weeks_to_start + MAX_LATE + 1):
        plan = cheapest(count, week, a.channels)
        if plan and (not found or plan.cost_eur < found[-1].cost_eur):
            found.append(replace(plan, lost_eur=lost(count, week, weeks_to_start, a)))
    return found


def lost(count: int, week: int, weeks_to_start: int, a: Assumptions) -> int:
    # Leute kommen nach und nach, im Schnitt fehlt während der Verspätung die Hälfte
    return round(max(0, week - weeks_to_start) * count / 2 * a.jobs_per_person * a.margin_per_job / 10) * 10


def follow(hires: dict[str, int], weeks_to_start: int, a: Assumptions) -> Plan | None:
    """Was ein schon gewählter Mix mit den heutigen Annahmen kostet und wie lange er dauert."""
    by = {c.key: c for c in a.channels}
    if not hires or not hires.keys() <= by.keys():
        return None
    week = next((w for w in range(1, 105) if all(by[k].hires_by(w) >= n for k, n in hires.items())), None)
    if week is None:
        return None
    cost = sum(by[k].fixed_eur + n * by[k].eur_per_hire for k, n in hires.items())
    return Plan(week, round(cost / 10) * 10, hires, lost(sum(hires.values()), week, weeks_to_start, a))


def moved(hires: dict[str, int], source: str, target: str, count: int) -> dict[str, int]:
    n = min(count, hires.get(source, 0))
    out = {**hires, source: hires.get(source, 0) - n, target: hires.get(target, 0) + n}
    return {k: v for k, v in out.items() if v}


@dataclass(frozen=True)
class Shift:
    source: Channel
    target: Channel
    count: int
    amount_eur: int
    keep: Plan
    move: Plan


def better_channel(hires: dict[str, int], weeks_to_start: int, a: Assumptions) -> Shift | None:
    """Die Verschiebung, die am meisten spart, wenn Gespräche einen Kanal deutlich günstiger zeigen. Grundgebühren im Plan gelten als bezahlt."""
    keep = follow(hires, weeks_to_start, a)
    if keep is None:
        return None
    by, found = {c.key: c for c in a.channels}, []
    for key in hires:
        old = by[key]
        for new in a.channels:
            if new.key == key or new.talks < MIN_TALKS or new.pass_rate < new.assumed_rate or new.eur_per_hire > CLEARLY * old.eur_per_hire:
                continue
            for n in range(1, hires[key] + 1):
                plan = follow(moved(hires, key, new.key, n), weeks_to_start, a)
                if plan is None:
                    continue
                paid = old.fixed_eur if n == hires[key] else 0
                plan = replace(plan, cost_eur=round((plan.cost_eur + paid) / 10) * 10)
                amount = n * new.eur_per_hire + (0 if new.key in hires else new.fixed_eur)
                found.append(Shift(old, new, n, round(amount / 10) * 10, keep, plan))
    best = min(found, key=lambda s: (s.move.total_eur, s.count), default=None)
    return best if best and best.move.total_eur < keep.total_eur else None


def choose(found: list[Plan]) -> list[tuple[str, Plan]]:
    """Höchstens drei Wege fürs Management: empfohlen (kleinste Summe aus Kosten und Entgang), schnellster, günstigster."""
    if not found:
        return []
    picks = [("Recommended", min(found, key=lambda p: (p.total_eur, p.weeks))), ("Faster", found[0]), ("Cheaper", found[-1])]
    out: list[tuple[str, Plan]] = []
    for label, plan in picks:
        if all(plan != other for _, other in out):
            out.append((label, plan))
    return out
