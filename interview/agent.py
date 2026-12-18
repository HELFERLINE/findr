"""The video interview, on Mazed's Percept-1. One session at a time, in English, over LiveKit."""

import asyncio
import logging
import os
import re
from pathlib import Path

import httpx
from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, RunContext, cli, function_tool
from livekit.plugins import lemonslice, mazed
from PIL import Image

load_dotenv(".env.local")
load_dotenv(".env")

API = os.getenv("HACKER_TOM_API", "http://127.0.0.1:8000")
AGENT_NAME = os.getenv("INTERVIEW_AGENT_NAME") or "hacker-tom"
AVATAR_IMAGE = Path(__file__).parent / "avatar.png"
SOPHIE_IMAGE = Path(__file__).parent / "avatar-sophie.png"
AVATAR_PROMPT = "A calm, friendly job interviewer. Small natural nods, listens attentively."
log = logging.getLogger("findr.interview")


def question_key(text: str) -> str:
    text = " ".join((text or "").casefold().split())
    return re.sub(r"^(?:question\s*)?\d+\s*[\.\)\:\-]\s*", "", text)


def same_question(left: str, right: str) -> bool:
    a, b = question_key(left), question_key(right)
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return len(shorter) >= 24 and shorter in longer


def merge_answer(answers: list, question: str, evidence: str, ok: bool) -> list:
    for index, item in enumerate(answers):
        if not same_question(item.get("question") or "", question):
            continue
        old = (item.get("evidence") or "").strip()
        new = (evidence or "").strip()
        if old and new and new.casefold() not in old.casefold():
            evidence = new if old.casefold() in new.casefold() else f"{old} {new}"
        else:
            evidence = new or old
        answers[index] = {"question": item.get("question") or question, "evidence": evidence, "ok": ok}
        return answers
    answers.append({"question": question, "evidence": evidence, "ok": ok})
    return answers


FALLBACK_NAME = "Tom"
FALLBACK_VOICE = "derek"
VOICES = {"derek", "sophie"}
STANDARD = {
    "role": "Food delivery rider",
    "intro": (
        "Hi, I'm {interviewer}, an AI interviewer from Findr. We're hiring food delivery riders in Singapore, flexible shifts, "
        "evenings and weekends. This takes about five minutes: six short questions, and you can use your camera."
    ),
    "questions": [
        "Please introduce yourself in two or three sentences.",
        "Do you have a driver's licence, or would you deliver by bike? If you have one, could you hold it up to the camera for a second?",
        "Have you worked in deliveries before, for example parcels, food or goods? Tell us briefly what you did.",
        "Do you have your own bike or e-bike and a smartphone for the rider app?",
        "Which days and hours could you work, especially evenings and weekends? And how well do you know the streets of Singapore?",
        "You arrive with an order, and the customer doesn't open the door or answer the phone. The food is getting cold. What do you do?",
    ],
    "vision_hint": "If you have your delivery bag or bike nearby, feel free to show it.",
}

server = AgentServer()


async def api(method: str, path: str, body: dict | None = None):
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.request(method, f"{API}{path}", json=body)
        response.raise_for_status()
        return response.json()


def interview_id_from_room(name: str) -> str | None:
    prefix = "interview-"
    return name[len(prefix):].split("-")[0] if name.startswith(prefix) else None


def interviewer_of(interview: dict | None) -> tuple[str, str]:
    name = (interview or {}).get("interviewer_name") or FALLBACK_NAME
    voice = (interview or {}).get("interviewer_voice") or FALLBACK_VOICE
    if voice not in VOICES:
        voice = FALLBACK_VOICE
    return name, voice


def with_interviewer(text: str, name: str) -> str:
    filled = (text or "").replace("{interviewer}", name)
    for other in ("Tom", "Sophie"):
        if other != name:
            filled = filled.replace(f"I'm {other}", f"I'm {name}").replace(f"I am {other}", f"I am {name}")
    return filled


def pick_questionnaire(questionnaires: list[dict], role: str) -> dict:
    """Nimmt das Questionnaire zur Rolle. Seed und Suche schreiben oft Food-Rider oder Rider, nicht den langen Namen."""
    if not questionnaires:
        return STANDARD
    role_l = (role or "").lower()
    exact = next((item for item in questionnaires if item.get("role") == role), None)
    if exact:
        return exact
    loose = next((
        item for item in questionnaires
        if (item.get("role") or "").lower() in role_l
        or role_l in (item.get("role") or "").lower()
        or ("rider" in role_l and "rider" in (item.get("role") or "").lower())
    ), None)
    return loose or questionnaires[0]


class InterviewAgent(Agent):
    def __init__(self, interview_id: str | None, candidate_id: str | None, questionnaire: dict, interviewer_name: str, directives: list[str] = ()):
        questions = "\n".join(f"{i}. {q}" for i, q in enumerate(questionnaire["questions"], 1))
        hint = questionnaire.get("vision_hint") or ""
        intro = with_interviewer(questionnaire.get("intro") or STANDARD["intro"], interviewer_name)
        rules = "\nManagement directives, always follow them:\n" + "\n".join(f"- {d}" for d in directives) if directives else ""
        super().__init__(
            instructions=(
                f"You are {interviewer_name}, an AI interviewer from Findr, interviewing a candidate. Speak English, keep replies short, "
                "and ask one question at a time. Always say that you are an AI. Read this intro in your own words, then ask the questions in order. "
                "After each answer, call record_answer with the question, a short evidence quote or what you saw, "
                "and ok true or false. When all questions are done, call finish with a score from 0 to 10 and a short summary.\n"
                f"Intro: {intro}\nQuestions:\n{questions}\nVision hint: {hint}{rules}"
            ),
        )
        self.interview_id = interview_id
        self.candidate_id = candidate_id

    @function_tool
    async def record_answer(self, context: RunContext, question: str, evidence: str, ok: bool) -> str:
        """Save one interview answer with evidence."""
        if not self.interview_id:
            return "No interview is attached to this room."
        try:
            interview = await api("GET", "/api/interviews")
            current = next((item for item in interview if item["id"] == self.interview_id), None)
            if current is None:
                return "Interview not found."
            answers = merge_answer(list(current.get("answers") or []), question, evidence, ok)
            body = {"answers": answers}
            if current.get("status") != "done" and current.get("score") is None:
                body["status"] = "running"
            await api("PATCH", f"/api/interviews/{self.interview_id}", body)
            return "Answer saved."
        except Exception:
            return "Could not save the answer."

    @function_tool
    async def finish(self, context: RunContext, score_0_10: int, summary: str) -> str:
        """Finish the interview with a score from 0 to 10 and a short summary."""
        if not self.interview_id:
            return "No interview is attached to this room."
        score = max(0, min(10, int(score_0_10)))
        try:
            await api("PATCH", f"/api/interviews/{self.interview_id}", {"status": "done", "score": score, "summary": summary})
            if self.candidate_id:
                await api("PATCH", f"/api/candidates/{self.candidate_id}", {"stage": "interviewed"})
            await api("POST", "/api/activities", {"agent": "gespraech", "text": "Interview finished", "cost_eur": 2})
            return "Interview finished."
        except Exception:
            return "Could not finish the interview."


def voice_session(voice: str) -> AgentSession:
    return AgentSession(llm=mazed.realtime.RealtimeModel(voice=voice))


async def close_avatar(avatar) -> None:
    try:
        await asyncio.wait_for(avatar.aclose(), 5)
    except Exception:
        pass


def portrait_for(voice: str) -> Path | None:
    """Tom uses avatar.png, Sophie only avatar-sophie.png; without a picture there is no face."""
    path = SOPHIE_IMAGE if voice == "sophie" else AVATAR_IMAGE
    return path if path.is_file() else None


async def session_with_avatar(ctx: JobContext, voice: str) -> AgentSession:
    """Gesicht nur zum passenden Bild und nur mit LemonSlice-Key. Sonst bleibt der Call bei der Stimme."""
    session = voice_session(voice)
    portrait = portrait_for(voice)
    if portrait is None:
        log.info("no portrait for %s, voice only", voice)
        return session
    if not os.getenv("LEMONSLICE_API_KEY"):
        log.info("no LEMONSLICE_API_KEY, voice only")
        return session
    avatar = lemonslice.AvatarSession(
        agent_image=Image.open(portrait).convert("RGB"),
        agent_prompt=AVATAR_PROMPT,
        idle_timeout=900,
    )
    try:
        await avatar.start(session, room=ctx.room)
        await avatar.wait_for_join(timeout=20)
        log.info("avatar joined via lemonslice key")
        return session
    except Exception:
        log.exception("avatar did not start, continuing voice only")
        await close_avatar(avatar)
        return voice_session(voice)


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext):
    await ctx.connect()
    interview_id = interview_id_from_room(ctx.room.name or "")
    candidate_id = None
    questionnaire, directives = STANDARD, []
    interviewer_name, interviewer_voice = FALLBACK_NAME, FALLBACK_VOICE
    try:
        interviews = await api("GET", "/api/interviews")
        interview = next((item for item in interviews if item["id"] == interview_id), None) if interview_id else None
        if interview:
            candidate_id = interview["candidate_id"]
            interviewer_name, interviewer_voice = interviewer_of(interview)
            if interview.get("status") != "done" and interview.get("score") is None:
                await api("PATCH", f"/api/interviews/{interview_id}", {"status": "running"})
            candidates = await api("GET", "/api/candidates")
            candidate = next((item for item in candidates if item["id"] == candidate_id), None)
            questionnaires = await api("GET", "/api/questionnaires")
            questionnaire = pick_questionnaire(questionnaires, candidate["role"] if candidate else "")
    except Exception:
        questionnaire = STANDARD
    try:
        directives = [d["text"] for d in await api("GET", "/api/management/directives") if d.get("active", True)]
    except Exception:
        pass
    session = await session_with_avatar(ctx, interviewer_voice)
    session.on("close", lambda _: ctx.shutdown())
    agent = InterviewAgent(interview_id, candidate_id, questionnaire, interviewer_name, directives)
    await session.start(agent=agent, room=ctx.room)
    await session.generate_reply(
        instructions=(
            f"Greet the candidate briefly as {interviewer_name}, an AI interviewer from Findr (always say that you are an AI), read the intro in your own words, "
            "then ask the first question."
        ),
    )


if __name__ == "__main__":
    cli.run_app(server)
