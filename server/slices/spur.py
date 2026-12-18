"""The trail of a decision: what led to it, what was chosen and what followed.

Only what is recorded: the store's table `spur` (which change set off which) and the ids that objects hold of each other.
Objects older than that table have only the ids, so steps and times are missing there.
"""

import json
import re

from fastapi import APIRouter, HTTPException

from server.slices import entscheiden
from server.slices.entscheiden_worte import euro, outcome, outlet
from server.store import Store

NAME = "spur"
PEOPLE = {"found": "found", "invited": "invited", "interviewed": "interviewed", "hired": "hired", "rejected": "turned down"}
CHANNELS = {"aktiv": "approved", "abgelehnt": "left out", "wartet": "waiting for you"}
GROWING = {"candidates", "interviews", "onboardings", "pools", "missions"}  # was aus ihnen wurde, gehört zur Spur, auch wenn ein Mensch den nächsten Schritt anstieß
NAMES_SHOWN = 4
TRUST = re.compile(r"now (\d+%), it started at (\d+%)")  # so schreibt es suche_brain.learn_from_candidate


def listed(names: list[str]) -> str:
    rest = len(names) - NAMES_SHOWN
    return ", ".join(names[:NAMES_SHOWN]) + (f" and {rest} more" if rest > 0 else "")


def learned(rule: str) -> dict:
    """Eine Regel aus suche_brain.learn_from_decision, der Betrag vorn, ohne die Frage in Klammern."""
    rule = rule.split(" (“")[0]
    if m := re.match(r"Management (pays|saves) (€[\d,]+)(?: more)?(.*)", rule):
        more = m[3].replace(" and waits ", ", waiting ")
        return dict(big=m[2], title=f"extra{more}" if m[1] == "pays" else f"saved{more}")
    return dict(title=rule)


def case(x: dict) -> str:
    return f"#auswertung/{x['region']}/{x['role']}"


class Log:
    """Die Tabelle `spur`, einmal gelesen für beliebig viele Spuren."""

    def __init__(self, store: Store):
        rows = store.db.execute("select at, kind, id, state, cause_kind, cause_id from spur order by at").fetchall()
        entries = [dict(at=a, kind=k, id=i, state=tuple(v) if isinstance(v := json.loads(s or "null"), list) else v, cause=(ck, ci) if ci else None) for a, k, i, s, ck, ci in rows]
        self.by_id: dict[str, list[dict]] = {}
        self.by_cause: dict[str, list[dict]] = {}
        for r in entries:
            self.by_id.setdefault(r["id"], []).append(r)
            if r["cause"]:
                self.by_cause.setdefault(r["cause"][1], []).append(r)


class Trail:
    def __init__(self, store: Store, decision: dict, log: Log | None = None):
        log = log or Log(store)
        self.store, self.d, self.by_id, self.by_cause = store, decision, log.by_id, log.by_cause
        mine = self.by_id.get(decision["id"], [])
        self.recorded = bool(mine)
        self.asked = mine[0] if mine else dict(at=decision["at"], kind="decisions", id=decision["id"], state=None, cause=None)
        self.chosen_at = next((r["at"] for r in mine if r["state"] is not None), None)
        self.spent = 0.0

    def name(self, candidate_id: str) -> str:
        return (self.store.get("candidates", candidate_id) or {}).get("name", "someone")

    def missing_before(self, row: dict, now: int) -> int | None:
        """Wie viele vor dieser Änderung fehlten, wenn es eine andere Zahl war."""
        older = [max(0, r["state"][0] - r["state"][1]) for r in self.by_id.get(row["id"], []) if r["state"] and r["at"] < row["at"]]
        return older[-1] if older and older[-1] != now else None

    def outcome(self, d: dict) -> dict:
        option = d["options"][d["chosen"]]
        return outcome(d, option["label"], option["cost_eur"], d["question"], (self.store.get("needs", d["need_id"] or "") or {}).get("role", ""))

    def tell(self, row: dict, items: list[dict], after: bool) -> dict | None:
        """Eine Karte für gleichartige Schritte, die zusammen passiert sind: ein Satz, seine Zahl (`big`) groß davor. None, wenn die Art nichts erzählt."""
        kind, state, x, n = row["kind"], row["state"], items[0], len(items)
        names = listed([i.get("name") or "" for i in items])
        if kind == "plans":
            return dict(lane="plan", title=f"“{x['text'].rstrip('.')}”", href="#auswertung")
        if kind == "needs":
            if state is None:  # nur der heutige Stand ist bekannt, nicht der von damals
                return dict(lane="plan", title=f"More people needed in {x['region']}", href=case(x))
            required, available = state
            missing = max(0, required - available)
            if missing == 0:
                return dict(lane="plan", title=f"Enough people in {x['region']} now", detail=f"{required} needed, {available} there", href=case(x))
            was = self.missing_before(row, missing) if after else None
            return dict(lane="plan", big=str(missing), title=f"missing in {x['region']}" + (f", was {was}" if was is not None else ""), detail=f"{required} needed, {available} there", href=case(x))
        if kind == "signals":
            return dict(lane="plan", big=str(n), title="new number" if n == 1 else "new numbers", detail=listed([i["source"] for i in items]), href="#data")
        if kind == "candidates" and not (after and state == "interviewed"):  # das sagt das Gespräch selbst
            what = PEOPLE.get(state, "on the list") if after or state in ("hired", "rejected") else "found"
            sources = listed(list(dict.fromkeys(i["source"] for i in items)))
            if n == 1:
                return dict(lane="people", title=f"{names} {what}" + (f" on {sources}" if what == "found" else ""), detail=sources, href="#suche")
            return dict(lane="people", big=str(n), title=f"people {what}", detail=f"{names}, {sources}", href="#suche")
        if kind == "interviews" and not (after and state == "scheduled"):
            people = listed([self.name(i["candidate_id"]) for i in items])
            if n == 1 and state == "done" and x["score"] is not None:
                return dict(lane="people", big=f"{x['score']} of 10", title=f"{people}’s interview", href="#gespraech")
            return dict(lane="people", title=f"Interview with {people}" + {"done": "", "running": ", running"}.get(state, " planned"), href="#gespraech")
        if kind == "onboardings" and state != "blocked":
            return dict(lane="people", title={"left": f"{names} left again", "done": "Onboarding finished"}.get(state, "Onboarding started"), detail=names, href="#data")
        if kind == "staff":
            return dict(lane="people", title="On the staff list", detail=names, href="#data")
        if kind == "channels" and state in CHANNELS:
            return dict(lane="search", big=str(n), title=f"ad channel{'' if n == 1 else 's'} {CHANNELS[state]}", detail=names, href="#suche")
        if kind == "pools" and state in ("found", "contacted", "active"):
            return dict(lane="search", big=str(n), title=("place" if n == 1 else "places") + {"found": " to find people", "contacted": " contacted", "active": " replied"}[state], detail=names, href="#suche")
        if kind == "missions" and state in ("queued", "done", "failed"):
            return dict(lane="search", big=str(n), title=("search job" if n == 1 else "search jobs") + {"queued": " planned", "done": " finished", "failed": " failed"}[state], detail=listed([i["goal"] for i in items]), href="#suche")
        if kind == "budgets":
            return dict(lane="search", big=euro(state if state is not None else x["monthly_eur"]), title=f"a month to search in {x['region']}", href="#suche")
        if kind == "activities" and x["text"].startswith(("Search started", "Search done", "Search paused")):
            title, _, detail = x["text"].partition(": ")
            people = re.search(r"(\d+) new people", detail)
            if people:
                return dict(lane="search", big=people[1], title="new people found", detail=detail, href="#suche") if people[1] != "0" else dict(lane="search", title="Searched, nobody new yet", detail=detail, href="#suche")
            return dict(lane="search", title=title, detail=detail, href="#suche")
        if kind == "lessons":
            trust = TRUST.search(x["rule"])
            if n == 1 and trust and x["source"]:
                return dict(lane="learned", big=f"{trust[2]} to {trust[1]}", title=f"Trust in {x['rule'].split(': ')[0]}", detail=x["rule"].split(". Trust")[0], href="#suche")
            if n == 1 and "hires who stay count" in x["rule"]:
                return dict(lane="learned", title="New hires from there stay", detail=x["rule"], href="#suche")
            return dict(lane="learned", detail=x["rule"], href="#suche", **learned(x["rule"])) if n == 1 else dict(lane="learned", big=str(n), title="lessons learned", detail=listed([i["rule"] for i in items]), href="#suche")
        if kind == "skills":
            return dict(lane="learned", title={"active": "In use from the next search", "proposed": "Waiting for your yes"}.get(x["status"], f"Skill {x['status']}"), detail=names, href="#data")
        if kind == "mandates":
            limit = f"up to {euro(x['max_eur'])}" if x["max_eur"] else "at no cost"
            return dict(lane="agent", big=("Up to" + limit[5:] if x["max_eur"] else "€0") if state else "", title="the agent decides alone now" if state else f"Could decide alone, {limit}", detail=x["topic"], href="#organization/decisions")
        if kind == "decisions":
            if x["decided_by"] == "mandat":
                return dict(lane="agent", big=euro(sum(i["options"][i["chosen"]]["cost_eur"] for i in items)), title="spent without asking you" if after else "decided alone", detail=listed([outlet(i) for i in items]), decision_id=items[-1]["id"], href="")
            if x["chosen"] is None:
                return dict(lane="agent", title=x["question"], detail="Waiting for you", decision_id=x["id"], href="")
            said = self.outcome(x)
            return dict(lane="agent", title=said["strong"], detail=x["question"], decision_id=x["id"], href="")
        if kind == "outbox":
            return dict(lane="people", big=str(n), title=("mail" if n == 1 else "mails") + (" sent" if all(i["status"] == "sent" for i in items) else " ready to send"), detail=listed([i["subject"] for i in items]), href="#data")
        if kind == "system_actions":
            return dict(lane="people", big=str(n), title=f"new step{'' if n == 1 else 's'} in {x['system']}", detail=names.replace("_", " "), href="#data")
        return None

    def steps(self, found: list[tuple[dict, str]], after: bool) -> list[dict]:
        """`found`: Zeile und id des Objekts, von dem sie kommt. Gleichartiges mit demselben Auslöser wird eine Karte.

        Was nichts erzählt, bekommt keine Karte; was daraus folgte, hängt dann am Schritt davor.
        """
        steps: dict[tuple, dict] = {}
        of_item: dict[str, dict | None] = {}
        for row, parent in found:
            near = of_item.get(parent)
            item = self.store.get(row["kind"], row["id"])
            if row["kind"] == "onboardings" and row["state"] == "running" and row["at"] and row["at"] > self.by_id[row["id"]][0]["at"]:  # wartete nur auf etwas
                continue
            # eingestellt oder abgesagt sagt schon die Entscheidung, die es war
            mine = row["kind"] == "candidates" and row["state"] in ("hired", "rejected") and (row["id"] == self.d["candidate_id"] if after else bool(row["cause"]) and row["cause"][0] == "decisions")
            if item is None or mine or self.tell(row, [item], after) is None:
                of_item.setdefault(row["id"], of_item.get(item["target_id"], near) if item and row["kind"] == "assessments" else near)
                continue
            alone = row["kind"] in ("decisions", "activities") and item.get("decided_by") != "mandat"
            key = (row["kind"], "" if row["kind"] == "decisions" else json.dumps(row["state"]), near and near["id"], row["id"] if alone else "")
            if key not in steps:
                steps[key] = dict(id=f"{'after' if after else 'before'}-{len(steps)}", at=row["at"], link=near and near["id"], col=near["col"] + 1 if near else 1, row=row, items={})
            steps[key]["items"][row["id"]] = item
            of_item[row["id"]] = steps[key]
        return [{k: v for k, v in s.items() if k not in ("items", "row")} | dict(big="", detail="") | self.tell(s["row"], list(s["items"].values()), after) for s in steps.values()]

    def learned_from(self, m: dict) -> list[dict]:
        done = [d for d in entscheiden.answers(self.store, entscheiden.key(m)) if d["at"] <= m["at"]]
        return done[-m["learned_from"]:]

    def mandate(self) -> dict | None:
        return next((m for m in self.store.all("mandates") if entscheiden.key(m) == entscheiden.key(self.d)), None)

    def history(self, kind: str, id: str, until: float) -> list[dict]:
        rows = [r for r in self.by_id.get(id, []) if r["at"] <= until]
        if rows or not (item := self.store.get(kind, id)):
            return rows
        return [dict(at=item["at"], kind=kind, id=id, state=None, cause=None)]

    def before(self) -> list[dict]:
        found, seen, me = [], {self.d["id"]}, self.d["id"]
        todo = [(*self.asked["cause"], me, self.asked["at"])] if self.asked["cause"] and not (self.d["need_id"] and self.asked["cause"][0] == "plans") else []
        if self.d["candidate_id"] and not todo:
            todo.append(("candidates", self.d["candidate_id"], me, self.asked["at"]))
        if self.d["need_id"] and self.d["kind"] != "hire":
            todo.insert(0, ("needs", self.d["need_id"], me, self.chosen_at or self.asked["at"]))
        while todo:
            kind, id, child, until = todo.pop(0)
            if id in seen:
                continue
            seen.add(id)
            # die letzte Fassung, auf die sich die Entscheidung stützt; bei einer Person, wie sie gefunden wurde
            rows = self.history(kind, id, until)
            if kind == "needs":  # die Frage kam, als noch jemand fehlte
                rows = [r for r in rows if not r["state"] or r["state"][0] > r["state"][1]] or rows[:0]
            shown = rows[:1] if kind == "candidates" and rows and rows[-1]["state"] not in ("hired", "rejected") else rows[-1:]
            found += [(r, child) for r in shown]
            todo += [(*r["cause"], id, r["at"]) for r in shown if r["cause"]]
            if kind == "interviews" and (talk := self.store.get(kind, id)):
                todo.insert(0, ("candidates", talk["candidate_id"], id, until))
        if self.d["decided_by"] == "mandat" and (m := self.mandate()):
            found += [({**r, "state": True}, me) for r in self.history("mandates", m["id"], self.asked["at"])[-1:]]
            out = self.steps(found, after=False)
            gate = next((s for s in out if s["lane"] == "agent"), None)
            if gate and (yes := self.learned_from(m)):
                out.append(dict(id="yeses", lane="agent", big=str(len(yes)), title="ads you agreed to" if self.d["topic"] == "Job ads" else "times you agreed", detail=listed([" ".join(self.outcome(d).values()) for d in yes]),
                                href="", at=yes[0]["at"], link=gate["id"], col=gate["col"] + 1, decision_id=yes[-1]["id"]))
            return out
        out = self.steps(found, after=False)
        m, eur = self.mandate(), self.d["options"][self.d["recommended"]]["cost_eur"] if self.d["options"] else 0
        if m and m["active"] and entscheiden.earnable(self.d) and eur > m["max_eur"] and any(r["state"] and r["at"] <= self.asked["at"] for r in self.by_id.get(m["id"], [])):
            out.append(dict(id="limit", lane="agent", big=euro(eur), title=f"is over the agent’s limit of {euro(m['max_eur'])}", detail="So it had to ask", href="#organization/decisions", at=self.asked["at"], link=None, col=1))
        return out

    def after(self) -> list[dict]:
        if self.d["chosen"] is None:
            return []
        me, found, seen = self.d["id"], [], {self.d["id"]}
        todo, walked = [(me, self.chosen_at or self.d["at"], float("inf"))], set()
        while todo:
            id, since, until = todo.pop(0)
            if id in walked:
                continue
            walked.add(id)
            for r in self.by_cause.get(id, []) + (self.by_id[id] if id in self.by_id and self.by_id[id][0]["kind"] in GROWING else []):
                if not since <= r["at"] < until or (r["id"], r["state"], r["at"]) in seen or r["id"] == me:
                    continue
                seen |= {(r["id"], r["state"], r["at"]), r["id"]}
                found.append((r, r["cause"][1] if r["cause"] and r["cause"][1] in seen else id))
                if r["kind"] == "activities":
                    self.spent += (self.store.get("activities", r["id"]) or {}).get("cost_eur", 0)
                elif r["kind"] != "decisions":  # was nach der nächsten Entscheidung kam, steht in deren eigener Spur
                    other = next((x["at"] for x in self.by_id[r["id"]] if x["at"] > r["at"] and x["cause"] and x["cause"][0] == "decisions" and x["cause"][1] != me), None)
                    todo.append((r["id"], r["at"], other + 0.001 if other else float("inf")))
        known = lambda x, kind, state: dict(at=x["at"] if x["at"] >= self.d["at"] else None, kind=kind, id=x["id"], state=state, cause=None)  # noqa: E731
        for kind in ("channels", "skills", "outbox"):
            found += [(known(x, kind, x.get("status")), me) for x in self.store.all(kind) if x.get("decision_id") == me and x["id"] not in seen]
        found += [(known(x, "lessons", None), me) for x in self.store.all("lessons") if x["evidence"].startswith(f"decision {me}:") and x["id"] not in seen]
        person = self.d["kind"] == "hire" and self.store.get("candidates", self.d["candidate_id"] or "")
        if person and person["stage"] in ("hired", "rejected") and person["id"] not in seen:
            found.append((dict(at=None, kind="candidates", id=person["id"], state=person["stage"], cause=None), me))
        if self.d["decided_by"] != "mandat" and (m := self.mandate()) and me in {d["id"] for d in self.learned_from(m)}:
            found = [(r, p) for r, p in found if r["id"] != m["id"]]
            found += [(r, me) for r in self.by_id.get(m["id"], [])[-1:] or [known(m, "mandates", m["active"])]]
            found += [(next(iter(self.by_id.get(d["id"], [])), known(d, "decisions", d["chosen"])), m["id"]) for d in self.store.all("decisions")
                      if d["decided_by"] == "mandat" and entscheiden.key(d) == entscheiden.key(m) and d["at"] >= m["at"]]
        out = self.steps(sorted(found, key=lambda f: f[0]["at"] or 0), after=True)
        return [s for s in out if s["title"] != "Search started" or not any(x["title"] in ("new people found", "Searched, nobody new yet") for x in out)]

    def show(self) -> dict:
        before, after = (sorted(side, key=lambda s: s["at"] or 0) for side in (self.before(), self.after()))
        return dict(decision=self.d, outcome=self.outcome(self.d) if self.d["chosen"] is not None else None, asked_at=self.asked["at"], chosen_at=self.chosen_at, recorded=self.recorded, spent_eur=round(self.spent, 2), before=before, after=after)


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/{id}", operation_id="decision_trail", description="What led to a decision, what was chosen and by whom, and what followed from it. Only recorded links, oldest first; `link` names the step that set it off, null means the decision itself.")
    async def trail(id: str) -> dict:
        decision = store.get("decisions", id)
        if decision is None:
            raise HTTPException(404, "Entscheidung gibt es nicht")
        return Trail(store, decision).show()

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
