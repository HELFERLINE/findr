"""The video interview with the voice agent, and the score.

Starts when somebody is invited. Creates interviews.
"""

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from livekit.api import (
    AccessToken,
    CreateAgentDispatchRequest,
    ListParticipantsRequest,
    LiveKitAPI,
    ParticipantInfo,
    ServerError,
    ServerErrorCode,
    VideoGrants,
)

from server.models import Option
from server.slices.entscheiden import Ask, ask
from server.store import Store

NAME = "gespraech"
PASS_SCORE = 7
AGENT_NAME = "hacker-tom"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
AVATAR_FILES = (
    Path("interview/avatar.png"),
    Path("web/public/avatar.png"),
    Path("web/dist/avatar.png"),
)

PERSONAS = (
    dict(name="Tom", voice="derek", pronoun="he"),
    dict(name="Sophie", voice="sophie", pronoun="she"),
)
FALLBACK = PERSONAS[0]
SOPHIE_KEYS = (
    "uni job", "university", "fh joanneum", "studenten", "studierenden", "instagram",
    "tiktok", "oeh", "öh job", "campus", "meta ads", "uni pool", "via uni",
)
TOM_KEYS = ("ams", "willhaben", "fastjobs", "jobstreet", "mycareersfuture", "talent memory", "karriere.at", "karriere-at", "indeed", "stepstone")

STANDARD = dict(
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
)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def public_base() -> str:
    load_dotenv(".env.local")
    load_dotenv(".env")
    return (os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")


def invite_link(interview_id: str) -> str:
    path = f"/#/call/{interview_id}"
    base = public_base()
    return f"{base}{path}" if base else f"#/call/{interview_id}"


def candidate_email(item: dict) -> str:
    for field in ("email", "message", "why", "source_url"):
        match = EMAIL.search(str(item.get(field) or ""))
        if match:
            return match.group(0)
    return ""


def interviewer_of(interview: dict | None) -> dict:
    name = (interview or {}).get("interviewer_name") or FALLBACK["name"]
    voice = (interview or {}).get("interviewer_voice") or FALLBACK["voice"]
    known = next((p for p in PERSONAS if p["name"] == name or p["voice"] == voice), None)
    if known and known["name"] == name:
        return known
    if voice == "sophie" or name == "Sophie":
        return PERSONAS[1]
    return FALLBACK


def with_invite_link(message: str, interview_id: str) -> str:
    link = invite_link(interview_id)
    text = message or ""
    found = re.search(rf"(?:https?://[^\s#]+)?/?#/call/{re.escape(interview_id)}", text)
    if found:
        return text[:found.start()] + link + text[found.end():]
    return f"{text}\nInterview: {link}" if text else f"Interview: {link}"


def with_invite_text(message: str, interview: dict) -> str:
    name = interviewer_of(interview)["name"]
    text = with_invite_link(message or "", interview["id"])
    line = f"{name} from Findr will interview you."
    if name in text and "will interview you" in text:
        return text
    return f"{line}\n{text}" if text else line


def match_persona(text: str) -> dict | None:
    hay = (text or "").lower()
    if any(key in hay for key in TOM_KEYS):
        return PERSONAS[0]
    if any(key in hay for key in SOPHIE_KEYS) or " uni" in f" {hay}" or hay.startswith("uni"):
        return PERSONAS[1]
    return None


def lead_bits(store: Store, candidate: dict) -> tuple[list[str], str]:
    """Kanal, Pool und Assessment zum Lead. Die Persona folgt dem Kanal, nicht der Person."""
    source = candidate.get("source") or ""
    why = source or "an unknown channel"
    url = candidate.get("source_url") or ""
    bits = [source, url]
    pool = None
    if "#pool=" in url:
        pool = store.get("pools", url.rpartition("#pool=")[2])
    if pool is None:
        pool = next((p for p in store.all("pools") if p.get("url") and p["url"] and p["url"] in url), None)
    if pool:
        bits.extend([pool.get("name") or "", pool.get("kind") or "", pool.get("place") or "", pool.get("how_to_reach") or ""])
        why = f"{source} ({pool.get('name') or pool.get('kind')})" if source else (pool.get("name") or pool.get("kind") or why)
        if pool.get("kind") == "uni":
            bits.append("uni job")
    assessment = next((
        a for a in store.all("assessments")
        if a.get("target_id") == candidate["id"] and a.get("target_kind") in ("candidates", "candidate")
    ), None)
    if assessment:
        bits.append(assessment.get("source") or "")
    hay = " ".join(bits).lower()
    need_id = candidate.get("need_id")
    for channel in store.all("channels"):
        if need_id and channel.get("need_id") and channel.get("need_id") != need_id:
            continue
        label = f"{channel.get('name') or ''} {channel.get('key') or ''}".lower()
        key = (channel.get("key") or "").lower()
        name = (channel.get("name") or "").lower()
        if (key and key in hay) or (name and name in hay) or (source and source.lower() in label):
            bits.append(label)
            if channel.get("name") and channel["name"] not in why:
                why = f"{why}, {channel['name']}" if why else channel["name"]
    return bits, why


def pick_persona(store: Store, candidate: dict) -> tuple[dict, str]:
    bits, why = lead_bits(store, candidate)
    for text in bits:
        persona = match_persona(text)
        if persona:
            return persona, why
    sophie = sum(1 for row in store.all("interviews") if (row.get("interviewer_name") or FALLBACK["name"]) == "Sophie")
    tom = sum(1 for row in store.all("interviews") if (row.get("interviewer_name") or FALLBACK["name"]) == "Tom")
    return (PERSONAS[1] if sophie < tom else PERSONAS[0]), f"{why}, so we alternate"


async def ensure_questionnaire(store: Store) -> None:
    rows = store.all("questionnaires")
    if not rows:
        await store.add("questionnaires", STANDARD)
        return
    for row in rows:
        intro = row.get("intro") or ""
        if "{interviewer}" not in intro and "I'm Tom" in intro:
            await store.update("questionnaires", row["id"], {"intro": intro.replace("I'm Tom", "I'm {interviewer}")})


async def attach_invite(store: Store, candidate: dict, interview: dict) -> dict:
    message = with_invite_text(candidate.get("message") or "", interview)
    if message != (candidate.get("message") or ""):
        candidate = await store.update("candidates", candidate["id"], {"message": message})
    await queue_invite(store, candidate, invite_link(interview["id"]))
    return candidate


async def queue_invite(store: Store, candidate: dict, link: str) -> None:
    related = f"candidates:{candidate['id']}"
    interview = next((row for row in store.all("interviews") if row["candidate_id"] == candidate["id"]), None)
    body = with_invite_text(candidate.get("message") or "", interview) if interview else (candidate.get("message") or f"Interview: {link}")
    existing = next((item for item in store.all("outbox") if item.get("related") == related and item.get("campaign") == "interview-invite"), None)
    if existing:
        if existing.get("body") != body:
            await store.update("outbox", existing["id"], {"body": body})
        return
    from server.slices.suche_email import email_outbox_add

    await email_outbox_add(
        store,
        candidate_email(candidate),
        "Interview invitation",
        body,
        related=related,
        campaign="interview-invite",
        created_by="gespraech",
    )


SHIFT_WORDS = re.compile(r"evening|weekend|abend|wochenende", re.I)
SHIFT_PHRASE = re.compile(r"evenings and weekends|abends und am wochenende", re.I)


def pay_line(wage: str, place: str, need: dict | None, company: dict) -> str:
    """Singapore has no SGD wage in the company, the need or world.json, so Pay stays off. Other markets keep their wage."""
    market = f"{(need or {}).get('region') or ''} {place}"
    if not re.search(r"singapore", market, re.I):
        return wage
    for source in (company.get("wage_range"), wage):
        text = str(source or "").strip()
        if text and re.search(r"SGD|S\$", text):
            return text
    return ""


def shift_line(company: dict, need: dict | None) -> str:
    """The job's shift, from a must-have or a short evenings/weekends phrase on the need. Not the company offer."""
    for item in company.get("must_haves") or []:
        text = str(item).strip()
        if text and SHIFT_WORDS.search(text):
            return text
    match = SHIFT_PHRASE.search(str((need or {}).get("reason") or ""))
    return match.group(0) if match else ""


def job_card(store: Store, interview_id: str) -> dict:
    """What the applicant sees before Start: role, company, place, pay, shifts, benefits. Empty fields stay out."""
    interview = store.get("interviews", interview_id)
    if interview is None:
        raise HTTPException(404, "This interview does not exist.")
    candidate = store.get("candidates", interview["candidate_id"]) or {}
    ad: dict = {}
    need_id = candidate.get("need_id") or ""
    need = store.get("needs", need_id) if need_id else None
    if need_id:
        try:
            from server.slices.suche_sourcing import job
            ad = job(store, need_id)
        except HTTPException:
            ad = {}
    from server.slices.suche_brain import company_for, profile_for
    role_key = (need or {}).get("role") or ad.get("role") or candidate.get("role") or ""
    company_row = company_for(store, profile_for(store, role_key) if role_key else None) or {}
    if not ad:
        ad = dict(
            role=candidate.get("role") or role_key,
            region=candidate.get("region") or "",
            company=(company_row.get("name") or "").replace(" (Demo)", ""),
            wage=company_row.get("wage_range", ""),
            benefits=company_row.get("benefits", []),
        )
    role = ad.get("role") or candidate.get("role") or ""
    title = "Food delivery rider" if re.search(r"rider", role, re.I) else role
    place = (ad.get("region") or candidate.get("region") or "").strip()
    company = (ad.get("company") or "").strip()
    wage = pay_line((ad.get("wage") or "").strip(), place, need, company_row)
    shifts = shift_line(company_row, need)
    about = (company_row.get("offer") or "").strip()
    if about and about == shifts:
        about = ""
    benefits = [str(item).strip() for item in (ad.get("benefits") or []) if str(item).strip()][:3]
    questionnaires = store.all("questionnaires")
    match = next((row for row in questionnaires if row.get("role") == (candidate.get("role") or role)), questionnaires[0] if questionnaires else None)
    out = {
        "interview_id": interview_id,
        "candidate_name": candidate.get("name") or "",
        "interviewer_name": interview.get("interviewer_name") or FALLBACK["name"],
        "questions": len((match or {}).get("questions") or []) or 6,
    }
    if title:
        out["role"] = title
    if company:
        out["company"] = company
    if place:
        out["place"] = place
    if wage:
        out["wage"] = wage
    if shifts:
        out["shifts"] = shifts
    if about:
        out["about"] = about
    if benefits:
        out["benefits"] = benefits
    return out


def router(store: Store) -> APIRouter:
    """Eigene Endpunkte, unter /api/gespraech."""
    api = APIRouter()

    @api.get("/base")
    async def base() -> dict:
        return {"base": public_base()}

    @api.get("/avatar.png")
    async def avatar_png() -> FileResponse:
        """The public picture of the interviewer, for the LiveKit avatar."""
        path = next((item for item in AVATAR_FILES if item.is_file()), None)
        if path is None:
            raise HTTPException(404, "Avatar image is missing.")
        return FileResponse(path, media_type="image/png")

    @api.get("/link/{interview_id}")
    async def link(interview_id: str) -> dict:
        if store.get("interviews", interview_id) is None:
            raise HTTPException(404, "This interview does not exist.")
        return {"url": invite_link(interview_id), "base": public_base()}

    @api.get("/job/{interview_id}")
    async def job(interview_id: str) -> dict:
        return job_card(store, interview_id)

    @api.post("/token/{interview_id}")
    async def token(interview_id: str) -> dict:
        """LiveKit token for the room interview-<id>: the candidate's camera and microphone."""
        if store.get("interviews", interview_id) is None:
            raise HTTPException(404, "This interview does not exist.")
        await ensure_questionnaire(store)
        load_dotenv(".env.local")
        load_dotenv(".env")
        url = os.getenv("LIVEKIT_URL", "")
        key = os.getenv("LIVEKIT_API_KEY", "")
        secret = os.getenv("LIVEKIT_API_SECRET", "")
        if not url or not key or not secret:
            raise HTTPException(503, "Video is not set up on this server yet.")
        room = f"interview-{interview_id}-{uuid4().hex[:6]}"
        jwt = (
            AccessToken(key, secret)
            .with_identity(f"candidate-{interview_id}")
            .with_name("Candidate")
            .with_grants(VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True))
            .to_jwt()
        )
        await dispatch_tom(url, key, secret, room)
        return {"token": jwt, "url": url, "room": room}

    return api


async def dispatch_tom(url: str, key: str, secret: str, room: str) -> None:
    """Holt Tom in den Raum. Automatischer Dispatch gilt nur beim ersten Anlegen des Raums."""
    async with LiveKitAPI(url, key, secret) as lkapi:
        try:
            present = await lkapi.room.list_participants(ListParticipantsRequest(room=room))
            if any(p.kind == ParticipantInfo.Kind.AGENT for p in present.participants):
                return
        except ServerError as err:
            if err.code != ServerErrorCode.NOT_FOUND:
                raise HTTPException(502, "Could not read the LiveKit room.") from err
        try:
            await lkapi.agent_dispatch.create_dispatch(
                CreateAgentDispatchRequest(agent_name=os.getenv("INTERVIEW_AGENT_NAME") or AGENT_NAME, room=room)
            )
        except ServerError as err:
            raise HTTPException(502, "Could not bring the interviewer into the room.") from err


async def startup(store: Store) -> None:
    await ensure_questionnaire(store)
    for interview in store.all("interviews"):
        if interview.get("interviewer_name") and interview.get("interviewer_voice"):
            continue
        candidate = store.get("candidates", interview["candidate_id"])
        if candidate is None:
            await store.update("interviews", interview["id"], {"interviewer_name": FALLBACK["name"], "interviewer_voice": FALLBACK["voice"]})
            continue
        persona, _why = pick_persona(store, candidate)
        await store.update("interviews", interview["id"], {"interviewer_name": persona["name"], "interviewer_voice": persona["voice"]})


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        """Läuft nach jeder Änderung an irgendeinem Objekt."""
        if kind == "candidates" and item.get("stage") == "invited":
            interview = next((row for row in store.all("interviews") if row["candidate_id"] == item["id"]), None)
            created = interview is None
            persona, why = pick_persona(store, item)
            if created:
                await ensure_questionnaire(store)
                interview = await store.add("interviews", {
                    "candidate_id": item["id"],
                    "status": "scheduled",
                    "interviewer_name": persona["name"],
                    "interviewer_voice": persona["voice"],
                })
            elif not interview.get("interviewer_name") or not interview.get("interviewer_voice"):
                interview = await store.update("interviews", interview["id"], {
                    "interviewer_name": persona["name"],
                    "interviewer_voice": persona["voice"],
                })
            await attach_invite(store, item, interview)
            if created:
                await store.add("activities", dict(
                    agent="gespraech",
                    text=f"{persona['name']} interviews {item['name']} because the lead came from {why}",
                    cost_eur=0,
                ))
            return
        if kind == "decisions" and item["kind"] == "hire" and item["chosen"] is not None and item["candidate_id"]:
            candidate, stage = store.get("candidates", item["candidate_id"]), "hired" if item["chosen"] == 0 else "rejected"
            if candidate and candidate["stage"] != stage:
                await store.update("candidates", candidate["id"], {"stage": stage})
                await store.add("activities", dict(agent="gespraech", text=f"{candidate['name']} {stage}", cost_eur=0))
            return
        if kind == "interviews" and item.get("score") is not None and item.get("status") != "done":
            # A later "running" (reconnect, or an answer saved after finish) must not hide a scored interview.
            await store.update("interviews", item["id"], {"status": "done"})
            return
        if kind == "interviews":
            stamps = {}
            now = utc_now()
            if item.get("status") == "running" and not item.get("started_at"):
                stamps["started_at"] = now
            if item.get("status") == "done" and not item.get("ended_at"):
                stamps["ended_at"] = now
            if stamps:
                item = await store.update("interviews", item["id"], stamps)
        if kind == "interviews" and not item.get("interviewer_name"):
            candidate = store.get("candidates", item["candidate_id"])
            persona = pick_persona(store, candidate)[0] if candidate else FALLBACK
            await store.update("interviews", item["id"], {
                "interviewer_name": persona["name"],
                "interviewer_voice": persona["voice"] or FALLBACK["voice"],
            })
            return
        if kind == "interviews" and item.get("status") == "done":
            candidate = store.get("candidates", item["candidate_id"])
            if candidate and candidate["source"].endswith("(invented)"):
                return  # Beispielgespräche der Prognose
            if candidate and candidate["stage"] in ("found", "invited"):
                await store.update("candidates", candidate["id"], {"stage": "interviewed"})
            name = candidate["name"] if candidate else "Unknown"
            question = f"Hire {name}?"
            if any(
                (decision.get("kind") == "hire" and decision.get("candidate_id") == item["candidate_id"])
                or (decision.get("asked_by") == "gespraech" and decision.get("topic") == "hiring" and decision.get("question") == question)
                for decision in store.all("decisions")
            ):
                return
            score = item.get("score")
            summary = item.get("summary") or "The interview is done. Please decide."
            reason = f"Score {score} of 10. {summary}" if score is not None else summary
            await ask(store, Ask(
                kind="hire",
                candidate_id=item["candidate_id"],
                need_id=candidate["need_id"] if candidate else None,
                asked_by="gespraech",
                topic="hiring",
                question=question,
                reason=reason,
                options=[
                    Option(label="Hire", cost_eur=0, weeks=0, detail="The person starts."),
                    Option(label="Reject", cost_eur=0, weeks=0, detail=reason),
                ],
                recommended=0 if score is not None and score >= PASS_SCORE else 1,
                reversible=False,
            ))

    return on_change
