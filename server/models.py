"""What the parts exchange. A new field here is at once in the API, the MCP server and the web app."""

from typing import Literal

from pydantic import BaseModel


class Plan(BaseModel):
    """Management: what is planned, for example a new market or a new project."""

    text: str
    region: str = ""
    role: str = ""
    start: str = ""


class Forecast(BaseModel):
    """Forecast: how many orders will come, and why."""

    region: str
    role: str
    jobs_per_week: int
    start: str
    trend: str


class Need(BaseModel):
    """Forecast: how many people are missing because of it."""

    region: str
    role: str
    required: int
    available: int
    start: str
    reason: str


class Option(BaseModel):
    label: str
    cost_eur: int
    weeks: int
    detail: str = ""


class Decision(BaseModel):
    """A question to management. `chosen` is the index of the chosen option."""

    kind: Literal["budget", "hire", "shift", "other"]
    question: str
    reason: str
    options: list[Option]
    chosen: int | None = None
    need_id: str | None = None
    candidate_id: str | None = None
    asked_by: str = ""
    topic: str = ""
    recommended: int = 0
    reversible: bool = True
    decided_by: Literal["", "mandat"] = ""


class Mandate(BaseModel):
    """What an agent may decide alone. Offered once it has learned what the human agrees to."""

    asked_by: str
    topic: str
    max_eur: int
    learned_from: int
    active: bool = False


class TalentPool(BaseModel):
    """Search: a place where suitable people are (uni, club, group, company, job board, school, community). Web sourcing finds pools, not individuals."""

    name: str
    url: str
    kind: Literal["uni", "verein", "gruppe", "firma", "jobboerse", "schule", "community", "other"] = "other"
    region: str = ""
    place: str = ""
    reach_estimate: int = 0
    how_to_reach: str = ""
    why: str = ""
    message: str = ""
    test_id: str = ""
    test_variant: int | None = None
    need_id: str | None = None
    draft_ready: bool = False  # an agent has the outreach ready; `contacted` only once a person has sent it
    status: Literal["found", "contacted", "active", "cold"] = "found"


class Candidate(BaseModel):
    """Search: a person found, with source and reason."""

    name: str
    role: str
    region: str
    source: str
    source_url: str
    why: str
    need_id: str | None = None
    message: str = ""
    stage: Literal["found", "invited", "interviewed", "hired", "rejected"] = "found"


class Competitor(BaseModel):
    """Search: who needs the same people in the same area."""

    name: str
    region: str
    source_url: str
    note: str


class Answer(BaseModel):
    question: str
    evidence: str
    ok: bool | None = None


class Interview(BaseModel):
    """Interview: what the person said and showed, and the score from 0 to 10."""

    candidate_id: str
    status: Literal["scheduled", "running", "done"] = "scheduled"
    answers: list[Answer] = []
    score: int | None = None
    summary: str = ""
    interviewer_name: str = ""
    interviewer_voice: str = ""
    started_at: str = ""
    ended_at: str = ""


class Questionnaire(BaseModel):
    """Interview: intro, five to six questions and a hint for the camera, per role."""

    role: str
    intro: str
    questions: list[str]
    vision_hint: str = ""


class Activity(BaseModel):
    """What an agent did and what it cost. The dashboard shows each one."""

    agent: Literal["auswertung", "suche", "gespraech", "management"]
    text: str
    cost_eur: float = 0


class Signal(BaseModel):
    """Search, data in: a number or a hint from outside (company data, market, public figures, job market)."""

    source: str
    kind: Literal["company", "market", "public", "jobs"]
    region: str = ""
    role: str = ""
    metric: str = ""
    value: float | None = None
    period: str = ""
    url: str = ""
    note: str = ""


class Budget(BaseModel):
    """Standing budget per region and month that agents may spend without approval. Anything above becomes a decision (kind=budget)."""

    region: str
    monthly_eur: int
    spent_eur: float = 0
    month: str
    note: str = ""


class Profile(BaseModel):
    """Search: playbook per industry and role. Where to look, what counts, what is a warning sign."""

    key: str
    industry: str
    role: str
    requirements: list[str] = []
    nice_to_have: list[str] = []
    catchment_mode: Literal["bike", "transit", "car"] = "car"
    catchment_min: int = 45
    source_types: list[str] = []
    signal_queries: list[str] = []
    red_flags: list[str] = []
    keywords: list[str] = []
    weights: dict[str, float] = {"trust": 1, "fit": 1, "quality": 1, "relevance": 1}
    job_terms: list[str] = []


class Company(BaseModel):
    """Search: what the agents know about the company."""

    name: str
    industry: str
    locations: list[str] = []
    wage_range: str = ""
    must_haves: list[str] = []
    no_gos: list[str] = []
    culture: str = ""
    notes: str = ""
    website: str = ""
    offer: str = ""
    tone: str = ""
    benefits: list[str] = []
    employment_model: Literal["", "employees", "freelance", "order_based", "mixed"] = ""
    business_model: str = ""


class Check(BaseModel):
    item: str
    must: bool = True
    status: Literal["erfuellt", "unbekannt", "nicht_erfuellt"] = "unbekannt"
    evidence: str = ""


class RedFlag(BaseModel):
    flag: str
    reason: str
    hard: bool = False


class Assessment(BaseModel):
    """Search: check of an entry (candidate, competitor, signal), the way a recruiter would do it.

    relevant is the hard filter (role and catchment area), fit comes from the checklist, trust from source x freshness x verifiability.
    """

    target_kind: str
    target_id: str
    profile_key: str = ""
    source: str = ""
    relevant: bool = True
    fit: int = 0
    trust: int = 0
    checklist: list[Check] = []
    red_flags: list[RedFlag] = []
    next_action: Literal["einladen", "ansprechen", "behalten", "anreichern", "pruefen", "verwerfen"] = "pruefen"
    reasons: list[str] = []
    enriched: bool = False


class Lesson(BaseModel):
    """Search: a rule the agents learned from a decision of management."""

    profile_key: str = ""
    source: str = ""
    rule: str
    evidence: str = ""
    weight: float = 0


class Step(BaseModel):
    key: str
    label: str
    status: Literal["offen", "laeuft", "fertig", "uebersprungen", "fehler"] = "offen"
    detail: str = ""


class Kaltstart(BaseModel):
    """Search, cold start: from a sentence like 'Delivery service in Singapore needs 20 riders from January' the agent builds profile, company, need, signals, feasibility and search, step by step."""

    text: str
    url: str = ""
    status: Literal["laeuft", "fertig", "fehler"] = "laeuft"
    steps: list[Step] = []
    need_id: str | None = None
    profile_key: str = ""
    company: str = ""


class Feasibility(BaseModel):
    """Search: honest verdict on whether a need can be filled, given pay, pool and competition."""

    need_id: str
    verdict: Literal["realistisch", "knapp", "unrealistisch"]
    summary: str
    numbers: dict[str, float | str] = {}
    reasons: list[str] = []
    decision_id: str | None = None


class Mission(BaseModel):
    """Search: a task from the Search Lead to a search agent, with its result."""

    agent: Literal["chef", "scout", "sourcer", "pruefer", "kanal", "researcher", "mailroom", "followup", "partner", "capacity"]
    region: str
    role: str = ""
    goal: str
    instructions: str = ""
    budget_eur: float = 0
    status: Literal["queued", "running", "done", "failed"] = "queued"
    result: str = ""
    why: str = ""
    need_id: str | None = None
    cost_eur: float = 0
    source: str = "chef"


class Channel(BaseModel):
    """Search, channels: a recommended way to reach people (free or paid), with estimated cost and applications.

    status: organisch (free, runs on the standing budget), empfohlen (paid, recommended), wartet (budget question open), aktiv (approved), abgelehnt (declined).
    group is the channel type of the forecast: ansprache (outreach), jobboerse (job board), social, empfehlung (referral).
    """

    need_id: str | None = None
    plan_id: str = ""
    key: str
    name: str
    region: str = ""
    role: str = ""
    paid: bool = False
    status: Literal["organisch", "empfohlen", "wartet", "aktiv", "abgelehnt"] = "organisch"
    group: str = ""
    cost_eur: int = 0
    cost_per_application_eur: float = 0
    expected_applications: int = 0
    weeks: int = 0
    why: str = ""
    ad_text: str = ""
    source: str = ""
    decision_id: str | None = None


class Message(BaseModel):
    """Search, team: a direct message between you and an agent (agent = scout, sourcer, pruefer, kanal ...)."""

    agent: str
    author: Literal["human", "agent"]
    text: str
    region: str = ""
    mission_id: str | None = None
    kind: str = "chat"


class ChiefMessage(BaseModel):
    """Management: one line of a conversation with the Chief Agent (operator chat or the board's Agent 1on1), kept across page loads."""

    audience: Literal["operator", "board"] = "board"
    role: Literal["user", "assistant"]
    text: str
    conversation_id: str = ""
    done: list[str] = []


class Connection(BaseModel):
    """Search, Connect: a data source a company plugged in (database, MCP server, Notion, sheet). Secrets never live here."""

    kind: Literal["database", "mcp", "notion", "sheet", "slack", "email"]
    name: str
    config: dict = {}
    status: Literal["testing", "ok", "error", "coming_soon"] = "testing"
    last_sync: float | None = None
    note: str = ""
    region: str = ""
    tools: list[str] = []

class Evidence(BaseModel):
    source: str
    url: str
    quote: str = ""
    effect_pct: float | None = None


class Hook(BaseModel):
    """Automations: an outgoing webhook subscription (Zapier, Make, n8n, Slack, Teams, any URL). Secret lives outside, signs with HMAC-SHA256."""

    name: str = ""
    events: list[str] = []
    url: str
    filter: dict = {}
    payload_template: str = ""
    preset: str = "generic"
    active: bool = True


class HookDelivery(BaseModel):
    """Automations: one delivery attempt series of an event to a hook."""

    hook_id: str
    event: str
    status: Literal["ok", "failed"] = "ok"
    http_code: int | None = None
    ms: int = 0
    attempts: int = 1
    error: str = ""


class InboundHook(BaseModel):
    """Automations: an incoming webhook with a field mapping, so Zapier, Make, an ATS or a company system can push data in."""

    name: str
    target: Literal["candidates", "applications", "signals", "staff", "needs", "emails"]
    field_map: dict = {}
    active: bool = True


class Workflow(BaseModel):
    """Automations: when an event (with a filter) happens, run actions (webhook, system_action, email_draft, mission, slack_message, rediscover)."""

    name: str
    when_event: str
    filter: dict = {}
    actions: list[dict] = []
    active: bool = True
    approved: bool = False
    runs: int = 0
    last_run: float | None = None
    last_result: str = ""


class OnboardingStep(BaseModel):
    type: Literal["collect_documents", "create_record", "send_message", "schedule", "equipment", "trigger_action"]
    label: str
    status: Literal["pending", "done", "blocked", "waiting"] = "pending"
    detail: str = ""
    action: str = ""
    at: float | None = None


class OnboardingFlow(BaseModel):
    """Onboarding: how a company brings a new hire in (template per role, derived by Grok from company knowledge, or set by hand)."""

    company: str
    role: str = ""
    source: str = "template"
    steps: list[OnboardingStep] = []


class Onboarding(BaseModel):
    """Onboarding and quality after the hire: steps for one hired person, then check-ins on day 7, 30 and 90."""

    candidate_id: str
    name: str = ""
    company: str = ""
    role: str = ""
    region: str = ""
    source: str = ""
    steps: list[OnboardingStep] = []
    documents: dict = {}
    status: Literal["running", "blocked", "done", "left"] = "running"
    started: float | None = None
    done: float | None = None
    checkins: list[dict] = []
    risk: str = ""
    outcome: str = ""


class SystemAction(BaseModel):
    """Onboarding: an action in a company system (HTTP webhook, MCP tool, or the Unity demo mock). Secrets never live here."""

    name: str
    system: str = "Unity"
    mode: Literal["mock", "webhook", "mcp"] = "mock"
    method: str = "POST"
    url: str = ""
    body_template: str = ""
    connection_id: str = ""
    tool: str = ""
    approved: bool = False
    irreversible: bool = False


class Talent(BaseModel):
    """Search, talent memory: a person from an earlier campaign or case (also rejected, interviewed, not hired), searchable for new needs."""

    name: str
    role: str
    region: str
    district: str = ""
    vehicle: str = ""
    driving_license: bool = False
    availability: str = ""
    languages: list[str] = []
    experience: str = ""
    last_contact: str = ""
    outcome: Literal["found", "invited", "interviewed", "hired", "rejected", "no_show", "withdrew", "not_hired_need_filled", "on_hold"] = "found"
    reject_reason: str = ""
    no_shows: int = 0
    interview_score: int | None = None
    campaign: str = ""
    candidate_id: str | None = None
    reactivated: list[str] = []
    demo: bool = False
    reason_codes: list[str] = []
    better_fit_roles: list[str] = []
    recontact_after: str = ""
    consent_other_employers: bool = False
    company: str = ""
    notes: str = ""
    rehire_ok: bool | None = None


class Partner(BaseModel):
    """Search, partner acquisition: a supply-side partner (e.g. restaurant) for a two-sided marketplace, found where riders sit idle."""

    name: str
    region: str
    place: str = ""
    address: str = ""
    cuisine: str = ""
    url: str = ""
    email: str = ""
    rating: float | None = None
    platform_status: Literal["not_listed", "competitor_only", "already_ours", "own_delivery", "unknown"] = "unknown"
    platforms: list[str] = []
    evidence: list[str] = []
    score: int = 0
    next_action: str = ""
    reasons: list[str] = []
    message: str = ""
    outreach_status: Literal["none", "draft", "waiting", "sent"] = "none"
    outbox_id: str | None = None
    osm_id: str = ""


class Driver(BaseModel):
    """Search, Researcher: a demand driver from context (weather, holidays, events), checked against company data. Complements the forecast, does not replace it."""

    region: str
    role: str
    name: str
    key: str = ""
    mechanism: str = ""
    metric: str = "jobs_per_week"
    effect_pct: float = 0
    period_from: str = ""
    period_to: str = ""
    confidence: float = 0
    raw_pct: float | None = None  # company weeks with the driver against those without, growth still in it
    detrended_pct: float | None = None  # the same without the general growth
    expected_pct: float | None = None  # what sources say, else the usual assumption, before looking at company data
    status: Literal["confirmed", "plausible", "contradicted", "spurious"] = "plausible"
    evidence_external: list[Evidence] = []
    evidence_company: str = ""
    note: str = ""


class FollowUp(BaseModel):
    """Search, Follow-up: one step of staying on it (nudge, slot proposal, reminder, no-show, congratulations, reply, appointment).

    text is a German draft for the person; nothing is sent without approval (it goes to the outbox).
    """

    target_kind: Literal["pools", "candidates", "interviews"]
    target_id: str
    rule: str
    attempt: int = 0
    channel: Literal["email", "sms", "phone", "activity"] = "email"
    text: str = ""
    why: str = ""
    due_at: float = 0
    slot_at: float | None = None
    status: Literal["draft", "done", "cancelled"] = "draft"


class Email(BaseModel):
    """Search, Mailroom: an incoming e-mail (IMAP, webhook or demo), classified and linked to a candidate, pool or interview."""

    from_addr: str
    from_name: str = ""
    subject: str = ""
    text: str = ""
    attachments: list[str] = []
    source: str = "webhook"
    message_id: str = ""
    category: Literal["application", "reply", "question", "scheduling", "spam", "other", ""] = ""
    status: Literal["new", "assigned", "answered", "discarded"] = "new"
    related_kind: str = ""
    related_id: str = ""
    summary: str = ""
    red_flags: list[str] = []
    draft_id: str = ""


class OutboxMail(BaseModel):
    """Search, Mailroom: an outgoing e-mail. Sent by SMTP only with a configured connection and an approval; otherwise it stays a draft."""

    to: str
    subject: str
    body: str
    related: str = ""
    campaign: str = ""
    status: Literal["draft", "approved", "sent", "failed"] = "draft"
    reason: str = ""
    decision_id: str | None = None
    created_by: str = "mailroom"


class CapacityPlan(BaseModel):
    """Search, Capacity: base load vs peaks per week and which kind of people to hire (permanent, seasonal, on-call freelance, flex pool)."""

    region: str
    role: str
    need_id: str | None = None
    employment_model: str = ""
    weeks: list[dict] = []
    mix: list[dict] = []
    summary: str = ""
    reasoning: str = ""
    costs: dict = {}
    urgency: str = ""
    channel_hint: str = ""


class Skill(BaseModel):
    """Search: a playbook an agent follows on top of its charter (from the library, learned in a review, or from a human)."""

    agent: str
    name: str
    description: str = ""
    instructions: str = ""
    source: Literal["library", "learned", "human"] = "library"
    status: Literal["proposed", "active", "retired", "rejected"] = "proposed"
    version: int = 1
    why: str = ""
    decision_id: str | None = None


class Staff(BaseModel):
    """Search, own staff: current and former employees, to check candidates against before inviting (already employed, former employee)."""

    name: str
    email: str = ""
    phone: str = ""
    region: str = ""
    role: str = ""
    status: Literal["active", "left"] = "active"
    left_at: str = ""
    left_reason: str = ""
    rehire_ok: bool | None = None
    company: str = ""
    source: str = ""


class RuleEvidence(BaseModel):
    """One piece of evidence for or against a source rule. Numbers only, never people."""

    type: Literal["own_outcomes", "regional_benchmark", "study", "competitor", "human"]
    claim: str
    numbers: dict[str, float] = {}
    url: str = ""
    quote: str = ""
    date: str = ""
    stance: Literal["for", "against", "neutral"] = "neutral"


class SourceRule(BaseModel):
    """Search, source rules: management says which sources or channels are preferred, come with a deal, or are blocked. Every agent follows them.

    pattern matches a domain, channel name/key or pool kind (case-insensitive substring). cost_factor scales channel costs (0.8 = 20 % off).
    """

    pattern: str
    kind: Literal["allow", "prefer", "block"] = "prefer"
    deal: str = ""
    cost_factor: float = 1.0
    region: str = ""
    role: str = ""
    reason: str = ""
    by: Literal["human", "agent"] = "human"
    active: bool = True
    decision_id: str | None = None
    evidence: list[RuleEvidence] = []
    confidence: float = 0


class Insight(BaseModel):
    """Search, Insights agent (analyst): a finding from the company's connected database, with a suggested hiring goal."""

    kind: Literal["trend", "seasonality", "weather", "churn", "coverage_gap", "partner_gap", "source_quality", "peak_hours"]
    title: str
    detail: str = ""
    numbers: dict = {}
    region: str = ""
    place: str = ""
    confidence: float = 0.7
    suggested_goal: dict | None = None
    connection_id: str = ""
    how: str = "rules"


KINDS: dict[str, type[BaseModel]] = {
    "followups": FollowUp,
    "plans": Plan,
    "forecasts": Forecast,
    "needs": Need,
    "decisions": Decision,
    "mandates": Mandate,
    "candidates": Candidate,
    "pools": TalentPool,
    "competitors": Competitor,
    "interviews": Interview,
    "questionnaires": Questionnaire,
    "activities": Activity,
    "signals": Signal,
    "budgets": Budget,
    "profiles": Profile,
    "companies": Company,
    "assessments": Assessment,
    "lessons": Lesson,
    "kaltstarts": Kaltstart,
    "feasibility": Feasibility,
    "messages": Message,
    "chief_messages": ChiefMessage,
    "missions": Mission,
    "skills": Skill,
    "channels": Channel,
    "connections": Connection,
    "emails": Email,
    "outbox": OutboxMail,
    "capacity_plans": CapacityPlan,
    "staff": Staff,
    "drivers": Driver,
    "talents": Talent,
    "onboarding_flows": OnboardingFlow,
    "onboardings": Onboarding,
    "system_actions": SystemAction,
    "hooks": Hook,
    "hook_deliveries": HookDelivery,
    "inbound_hooks": InboundHook,
    "workflows": Workflow,
    "partners": Partner,
    "source_rules": SourceRule,
    "insights": Insight,
}
