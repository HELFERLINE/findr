"""What came of a decision, as one finished sentence: the strong word first (`strong`), then the rest (`rest`)."""

import re


def euro(n: float) -> str:
    return f"€{n:,.0f}" if n == int(n) else f"€{n:,.2f}"


def riders(n: int, role: str) -> str:
    one, more = ("rider", "riders") if "rider" in role.lower() else ("person", "people")
    return f"{n} {one if n == 1 else more}"


SOCIAL = re.compile(r"(Instagram|TikTok|Facebook)\b.* in ([A-Z]\w+)")


def outlet(d: dict) -> str:
    """Wo eine Anzeige steht, so kurz wie man es sagt."""
    if m := SOCIAL.search(d["question"]):
        return f"{m[1]} in {m[2]}"
    if m := re.search(r"(?:rider|job) ad on (\S+?)\?", d["question"]):
        return m[1]
    place = d["options"][0]["detail"].split(",")[0] if d["options"] else ""
    return {"Social media": "social media", "Front page": "the front page"}.get(place, place)


def is_ad(d: dict) -> bool:
    return d["topic"] in ("Job ads", "job ad", "Stellenanzeige", "Social ads")


def workflow(name: str) -> str:
    """„Hire → Unity employee + Slack“ heißt: wer eingestellt wird, geht dorthin."""
    when, _, then = name.partition(" → ")
    places = [p.split()[0] for p in then.split(" + ") if p.strip()]
    if when == "Hire" and places:
        return "New hires now go to " + " and ".join([", ".join(places[:-1]), places[-1]] if places[1:] else places)
    return f"“{name}” now runs by itself"


def outcome(d: dict, label: str, cost: int, question: str, role: str = "") -> dict:
    """`label`, `cost` und `question` sind der Wortlaut von damals, denn eine Frage kann sich seither geändert haben."""
    yes = bool(d["options"]) and label == d["options"][0]["label"]
    money = euro(cost) if cost else ""
    say = lambda strong, rest="": dict(strong=strong, rest=rest)  # noqa: E731
    if d["kind"] == "hire" and (m := re.match(r"Hire (.+)\?$", question)):
        return say(f"{'Hired' if yes else 'Turned down'} {m[1]}")
    if m := re.match(r"How should we find (one person|(\d+) people) for (.+)\?$", question):
        return say(f"{riders(int(m[2] or 1), role)} for {m[3]}", money)
    if m := re.match(r"Find (\d+) \w+ through (.+) instead of (.+)\?$", question):
        return say(f"{riders(int(m[1]), role)} through {m[2]}", f"not {m[3]}") if yes else say("Kept the plan", f"still {m[3]}, not {m[2]}")
    if m := SOCIAL.search(question):
        return say(f"{m[1]} ad in {m[2]}" if cost else f"No {m[1]} ad in {m[2]}", money)
    if m := re.match(r"Order (\d+) (.+)\?$", question):
        return say(f"{m[1]} {m[2]}" if yes else f"No {m[2]}", money)
    if m := re.match(r"Book a (.+)\?$", question):
        return say(m[1].capitalize() if yes else f"No {m[1]}", money)
    if m := re.match(r"How should the (\d+) new riders in (.+) get their bikes\?$", question):
        return say(f"Bikes for {m[1]} riders in {m[2]}", ", ".join(filter(None, [label.lower(), money])))
    if is_ad(d):
        return say(f"{'Ad' if cost else 'No ad'} on {outlet(d)}", money)
    if m := re.match(r"(Install|Update) skill '(.+)' for (.+)\?$", question):
        return say(f"{'New skill' if m[1] == 'Install' else 'Better skill'} for the {m[3]}" if yes else f"No new skill for the {m[3]}", m[2])
    if m := re.match(r"Turn on workflow '(.+)'\?$", question):
        return say(workflow(m[1])) if yes else say("Left off", f"“{m[1]}”")
    if m := re.match(r"Set up (.+?) in (.+?):", question):
        return say(f"{m[1]} set up in {m[2]}" if yes else f"{m[1]} not set up in {m[2]}")
    if m := re.match(r"(?:Standing|Monthly) budget (?:for )?(.+) is used up", question):
        return say(f"{money} more for the search in {m[1]}") if cost else say(f"Search in {m[1]} waits", "until next month")
    if m := re.match(r"Block (.+) as a source\?$", question):
        return say(f"{'Blocked' if yes else 'Still using'} {m[1]}", "as a source")
    if m := re.match(r"(.+) missed the interview twice", question):
        return say(f"{'Turned down' if yes else 'Another chance for'} {m[1]}", "missed two interviews")
    if m := re.match(r"Send e-mail campaign “(.+)” \((\d+) mail", question):
        return say(f"{m[2]} mail{'' if m[2] == '1' else 's'} {'approved' if yes else 'kept as a draft'}", m[1])
    return say(", ".join(filter(None, [label, money])), question.rstrip("?"))


def group(d: dict) -> str:
    """Was im Verlauf zusammengehört: Anzeigen derselben Stelle."""
    return f"{d['asked_by']}/ads" if is_ad(d) else ""
