"""Answer people in their language: German in, German out; English otherwise. UI texts stay English."""

import re

RULE = "Reply in the same language as the user's last message (German gets German, English gets English)."
WORDS = set("ich du wir sie der die das und nicht ist sind wie was wo wann warum wer bitte danke noch nur auch mit für von bei aus auf haben hat wird werden kannst können soll sollen gibt stehen viel viele leute geld kosten such suche suchen brauchen brauche mehr heute morgen gerade schon jetzt mal ein eine einen dem den des im zum zur oder aber doch welche welcher".split())


def german(text: str) -> bool:
    """A small guess: umlauts or ß, or enough common German words."""
    t = (text or "").lower()
    if re.search(r"[äöüß]", t):
        return True
    words = re.findall(r"[a-z]+", t)
    return bool(words) and sum(w in WORDS for w in words) >= max(1, len(words) // 5)
