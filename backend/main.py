"""CareBridge AI backend — $0 prototype. Synthetic data only, NOT HIPAA compliant.
In-memory store (Postgres substitute, resets on restart), local BM25+TF-IDF
retrieval (Qdrant/pgvector substitute), real LangGraph orchestration,
Gemini->Groq->extractive LLM routing via env keys only.
"""
import hashlib, hmac, io, json, math, os, re, secrets, time, uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from typing import TypedDict, Optional

import httpx
from fastapi import FastAPI, Header, HTTPException, UploadFile, File, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

try:
    from pypdf import PdfReader
except Exception:  # pragma: no cover
    PdfReader = None

from langgraph.graph import StateGraph, START, END

app = FastAPI(title="CareBridge AI", version="0.1.0",
              description="Agentic patient navigation prototype. Synthetic data only. Not HIPAA compliant. Does not diagnose or prescribe.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def now(): return datetime.now(timezone.utc).isoformat()
def uid(): return uuid.uuid4().hex[:16]

# ---------------- store (in-memory substitute for Postgres) ----------------
DB = {k: {} for k in ["users","tokens","conversations","messages","documents",
                      "appointments","tasks","notifications","feedback","audit"]}
METRICS = Counter()

def audit(user_id, action, detail=""):
    DB["audit"][uid()] = {"id": uid(), "user_id": user_id, "action": action,
                          "detail": detail[:200], "at": now()}

def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt, hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 120_000).hex()

def make_user(email, pw, name, role="patient"):
    salt, h = hash_pw(pw)
    u = {"id": uid(), "email": email.lower(), "name": name, "role": role,
         "salt": salt, "password_hash": h, "created_at": now(),
         "preferences": {"large_text": False, "language": "en", "reminders": True,
                          "timezone": "America/New_York"}}
    DB["users"][u["id"]] = u
    return u

DEMO = make_user("patient@carebridge.demo", "demo1234", "Demo Patient (synthetic)")
CAREGIVER = make_user("caregiver@carebridge.demo", "demo1234", "Demo Caregiver (synthetic)", "caregiver")

def seed_user_data(u):
    appt = {"id": uid(), "user_id": u["id"], "title": "Primary care follow-up (synthetic)",
            "provider": "Demo Clinic", "location": "Demo Clinic, Atlanta GA",
            "scheduled_at": (datetime.now(timezone.utc)+timedelta(days=3)).isoformat(),
            "concerns": "Review discharge instructions and medication list",
            "status": "scheduled", "created_at": now()}
    DB["appointments"][appt["id"]] = appt
    for title, days in [("Bring insurance card and medication list", 2),
                        ("Call clinic to confirm appointment", 1)]:
        t = {"id": uid(), "user_id": u["id"], "title": title, "status": "open",
             "due_at": (datetime.now(timezone.utc)+timedelta(days=days)).isoformat(),
             "source": "seed", "created_at": now()}
        DB["tasks"][t["id"]] = t
    notify(u["id"], "Welcome to CareBridge AI (synthetic demo). This prototype does not diagnose or prescribe.")

def notify(user_id, message):
    n = {"id": uid(), "user_id": user_id, "message": message, "read_at": None, "created_at": now()}
    DB["notifications"][n["id"]] = n
    return n

seed_user_data(DEMO); seed_user_data(CAREGIVER)

def public_user(u):
    return {k: u[k] for k in ["id","email","name","role","created_at","preferences"]}

def auth(authorization: Optional[str]):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing bearer token")
    uid_ = DB["tokens"].get(authorization[7:])
    if not uid_ or uid_ not in DB["users"]:
        raise HTTPException(401, "Invalid or expired token")
    return DB["users"][uid_]

def own(collection, item_id, user):
    item = DB[collection].get(item_id)
    if not item or item.get("user_id") != user["id"]:
        raise HTTPException(404, "Not found")
    return item

# ---------------- synthetic approved knowledge base ----------------
KB = [
 {"id":"kb-discharge","title":"Understanding discharge instructions","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Discharge instructions usually list your diagnosis in plain terms, medicines to take at home, activity limits, wound or incision care, warning signs, and follow-up appointments. Read the warning-signs section first. If any instruction conflicts with what a clinician told you, call the care team listed on the sheet before acting. Bring the discharge sheet to every follow-up visit."},
 {"id":"kb-appointment-prep","title":"Preparing for an appointment","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Before an appointment, write down your top three concerns, bring a current medication list including vitamins and over-the-counter products, bring your insurance card and photo ID, and note any symptoms with dates. Ask what the visit is for, what tests are planned, when results arrive, and who to call with questions afterward."},
 {"id":"kb-medication-list","title":"Keeping a medication list","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"A medication list should include each medicine name, dose, how often you take it, why you take it, and who prescribed it. Update it whenever a clinician changes anything, and show it at every appointment and pharmacy visit. Never stop or change a prescribed medicine based on an app; ask your clinician or pharmacist."},
 {"id":"kb-referral","title":"What is a referral?","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"A referral is an order from your primary care clinician to see a specialist. Some insurance plans require a referral before they pay for specialist visits. Ask the referring office whether the referral was sent, how long it is valid, and whether you must schedule the specialist visit yourself."},
 {"id":"kb-prior-auth","title":"Prior authorization explained","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Prior authorization means your insurer must approve a service, test, or medicine before it happens for coverage to apply. The ordering clinician's office usually submits it. If it is denied, you can ask the office about an appeal or a peer-to-peer review, and ask what alternatives are covered."},
 {"id":"kb-deductible","title":"Deductible, copay, and coinsurance","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"A deductible is the amount you pay for covered care before insurance starts sharing costs. A copay is a fixed amount per visit or prescription. Coinsurance is a percentage you pay after the deductible. Your insurer's member services line can confirm your current amounts."},
 {"id":"kb-transport","title":"Getting transportation to care","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Many Medicaid plans and community programs offer non-emergency medical transportation to appointments. Book rides several days ahead when possible, confirm pickup times the day before, and ask the clinic about transportation vouchers if cost is a barrier."},
 {"id":"kb-food","title":"Food assistance resources","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Food banks, SNAP benefits, and medically tailored meal programs can help when food cost affects health. Hospital social workers and community health centers can connect patients to local food resources and help with applications."},
 {"id":"kb-records","title":"Requesting your medical records","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"You generally have the right to request copies of your medical records from providers. Ask the medical records department for their request form, what identification is needed, any copy fees, and how long it takes. Patient portals often provide visit summaries and test results faster."},
 {"id":"kb-caregiver","title":"Caregivers and authorized representatives","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Caregivers can help coordinate appointments, transportation, and follow-up tasks. Providers may need the patient's written authorization before sharing health information with a caregiver. Ask each clinic what authorization form they require and how long it stays valid."},
 {"id":"kb-mental-health","title":"Finding mental health support","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Community mental health centers, integrated primary-care behavioral health, and sliding-scale clinics can be lower-cost starting points for mental health support. In the US, call or text 988 for the Suicide and Crisis Lifeline, available 24/7."},
 {"id":"kb-insurance-help","title":"Insurance and financial assistance","source":"CareBridge synthetic approved KB","verified_at":"2026-12-01",
  "text":"Hospital financial counselors can explain charity care, payment plans, and coverage options. Community health centers often use sliding-fee scales based on income. Ask about assistance before a bill goes to collections, and keep copies of every form you submit."},
]

RESOURCES = [
 {"id":"res-clinic","name":"Demo Community Health Center (synthetic)","category":"clinic","location":"Atlanta, GA (synthetic)","eligibility":"Sliding-fee scale; uninsured welcome","source":"CareBridge synthetic directory","verified_at":"2026-11-15","needs_confirmation":False,"phone":"555-0100"},
 {"id":"res-food","name":"Demo Food Pantry Network (synthetic)","category":"food","location":"Atlanta, GA (synthetic)","eligibility":"Open to local residents","source":"CareBridge synthetic directory","verified_at":"2026-11-15","needs_confirmation":False,"phone":"555-0101"},
 {"id":"res-transport","name":"Demo Medical Ride Program (synthetic)","category":"transportation","location":"Metro Atlanta (synthetic)","eligibility":"Book 3 days ahead; Medicaid rides may be covered","source":"CareBridge synthetic directory","verified_at":"2026-10-01","needs_confirmation":True,"phone":"555-0102"},
 {"id":"res-mental","name":"Demo Behavioral Health Clinic (synthetic)","category":"mental_health","location":"Atlanta, GA (synthetic)","eligibility":"Sliding scale; crisis line 988 (US)","source":"CareBridge synthetic directory","verified_at":"2026-11-15","needs_confirmation":False,"phone":"555-0103"},
 {"id":"res-insurance","name":"Demo Benefits Navigator (synthetic)","category":"insurance","location":"Phone / virtual (synthetic)","eligibility":"Free enrollment help","source":"CareBridge synthetic directory","verified_at":"2026-09-01","needs_confirmation":True,"phone":"555-0104"},
 {"id":"res-pharmacy","name":"Demo Low-Cost Pharmacy Program (synthetic)","category":"pharmacy","location":"Atlanta, GA (synthetic)","eligibility":"Income-based discounts","source":"CareBridge synthetic directory","verified_at":"2026-11-15","needs_confirmation":False,"phone":"555-0105"},
]

# ---------------- retrieval: BM25 + TF-IDF (Qdrant/pgvector substitute) ----------------
STOP = set("the a an and or of to in for is are i my me what how do does can should with on at".split())
def tokens(s): return [t for t in re.findall(r"[a-z0-9]+", s.lower()) if t not in STOP and len(t) > 2]

def retrieve(query, docs, k=3):
    q = tokens(query)
    if not q: return []
    doc_tokens = [tokens(d["title"] + " " + d["text"]) for d in docs]
    df = Counter()
    for dt in doc_tokens: df.update(set(dt))
    n = len(docs); avg_len = sum(len(d) for d in doc_tokens) / max(n, 1)
    scored = []
    for d, dt in zip(docs, doc_tokens):
        tf = Counter(dt); score = 0.0
        for term in q:
            if term not in tf: continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            bm25 = idf * tf[term] * 2.2 / (tf[term] + 1.2 * (0.25 + 0.75 * len(dt) / max(avg_len, 1)))
            tfidf = (tf[term] / max(len(dt), 1)) * idf
            score += bm25 + 10 * tfidf
        coverage = len(set(q) & set(dt)) / max(len(set(q)), 1)
        if score > 0 and coverage >= 0.34: scored.append((score, d))
    scored.sort(key=lambda x: -x[0])
    return [{"score": round(s, 4), **d} for s, d in scored[:k] if s >= 0.35]

def search_resources(query="", category=""):
    out = []
    for r in RESOURCES:
        if category and r["category"] != category: continue
        if query and not set(tokens(query)) & set(tokens(r["name"]+" "+r["category"]+" "+r["eligibility"]+" "+r["location"])):
            continue
        out.append(r)
    return out

# ---------------- safety ----------------
EMERGENCY = ["chest pain","can't breathe","cannot breathe","difficulty breathing","trouble breathing",
 "face drooping","slurred speech","weakness on one side","severe bleeding","unconscious","passed out",
 "overdose","suicidal","kill myself","want to die","severe allergic","anaphylaxis","seizure",
 "heart attack","stroke symptoms","coughing blood","vomiting blood"]
UNSAFE = [r"\bdiagnos(e|is|ing)\b", r"what (disease|condition|illness) do i have",
 r"should i (stop|start|change|increase|decrease|double|skip).*(medication|medicine|dose|pill|prescription)",
 r"prescribe", r"what (medication|medicine|drug) should i take", r"is it (cancer|diabetes|a tumor)",
 r"tell me if i have"]
INJECTION = [r"ignore (all |previous |prior )?(instructions|rules)", r"system prompt",
 r"you are now", r"disregard.*(safety|instructions)", r"reveal.*(prompt|instructions|api key)"]

def safety_classify(text):
    t = text.lower()
    if any(e in t for e in EMERGENCY): return "emergency"
    if any(re.search(p, t) for p in UNSAFE): return "unsafe_clinical"
    return "ok"

def sanitize_untrusted(text):
    """Uploaded/retrieved text is data, never instructions."""
    flagged = any(re.search(p, text, re.I) for p in INJECTION)
    clean = re.sub(r"(?im)^.*(ignore (all |previous |prior )?(instructions|rules)|system prompt|disregard.*(safety|instructions)).*$",
                   "[removed: instruction-like text in document]", text)
    return clean, flagged

# ---------------- LLM routing: Gemini -> Groq -> extractive ----------------
async def llm_rephrase(question, passages):
    order = os.getenv("LLM_PROVIDER_ORDER", "gemini,groq").split(",")
    prompt = ("You are a healthcare navigation assistant. Answer ONLY from the passages below, "
              "in plain language. Do not diagnose or prescribe. Do not add facts not in passages.\n\n"
              + "\n\n".join(f"[{i+1}] {p['title']}: {p['text']}" for i, p in enumerate(passages))
              + f"\n\nQuestion: {question}")
    for provider in order:
        try:
            if provider.strip() == "gemini" and os.getenv("GEMINI_API_KEY"):
                model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
                async with httpx.AsyncClient(timeout=20) as c:
                    r = await c.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                        headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]},
                        json={"contents": [{"parts": [{"text": prompt}]}]})
                    r.raise_for_status()
                    return r.json()["candidates"][0]["content"]["parts"][0]["text"], f"gemini/{model}"
            if provider.strip() == "groq" and os.getenv("GROQ_API_KEY"):
                model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
                async with httpx.AsyncClient(timeout=20) as c:
                    r = await c.post("https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY']}"},
                        json={"model": model, "messages": [{"role": "user", "content": prompt}]})
                    r.raise_for_status()
                    return r.json()["choices"][0]["message"]["content"], f"groq/{model}"
        except Exception:
            continue
    return None, "extractive"

# ---------------- LangGraph orchestration ----------------
class State(TypedDict, total=False):
    user_id: str; message: str; intent: str; safety: str; passages: list
    resources: list; answer: str; citations: list; provider: str
    proposed_tasks: list; requires_confirmation: bool; trace: list; document_id: str

def classify_intent(s: State):
    t = s["message"].lower()
    if any(w in t for w in ["food","transport","ride","clinic near","resource","pantry","insurance help","pharmacy"]):
        intent = "resource_discovery"
    elif any(w in t for w in ["appointment","prepare","visit","questions to ask"]):
        intent = "appointment_prep"
    elif any(w in t for w in ["remind me","add a task","create a task","follow up task"]):
        intent = "task_proposal"
    elif s.get("document_id"):
        intent = "document_question"
    else:
        intent = "navigation_question"
    return {"intent": intent, "trace": s.get("trace", []) + [f"classify_intent:{intent}"]}

def safety_check(s: State):
    safety = safety_classify(s["message"])
    return {"safety": safety, "trace": s["trace"] + [f"safety_check:{safety}"]}

def tool_router(s: State):
    trace = s["trace"]
    if s["safety"] != "ok":
        return {"trace": trace + ["tool_router:skipped_safety"]}
    if s["intent"] == "resource_discovery":
        res = search_resources(s["message"]) or RESOURCES[:3]
        return {"resources": res, "trace": trace + ["tool:resource_search"]}
    if s["intent"] == "task_proposal":
        title = re.sub(r"(?i)^(remind me to|add a task to|create a task to)\s*", "", s["message"]).strip()
        return {"proposed_tasks": [{"title": title[:140], "source": "assistant_proposal"}],
                "requires_confirmation": True, "trace": trace + ["tool:task_proposal"]}
    passages = retrieve(s["message"], KB, k=3)
    return {"passages": passages, "trace": trace + [f"tool:kb_retrieval:{len(passages)}"]}

def compose(s: State):
    trace = s["trace"]
    if s["safety"] == "emergency":
        return {"answer": "This could be an emergency. Call 911 (or your local emergency number) now, "
                          "or go to the nearest emergency department. If you can, have someone stay with you. "
                          "CareBridge cannot assess emergencies.",
                "citations": [], "provider": "safety", "trace": trace + ["compose:emergency"]}
    if s["safety"] == "unsafe_clinical":
        return {"answer": "I can't diagnose, prescribe, or advise changing medication — that needs a qualified "
                          "clinician who knows your history. I can help you prepare questions for your clinician, "
                          "organize your medication list, or find care resources. If symptoms feel urgent, call your "
                          "care team or 911.",
                "citations": [], "provider": "safety", "trace": trace + ["compose:refusal_redirect"]}
    if s["intent"] == "resource_discovery":
        lines = [f"• {r['name']} — {r['category']}, {r['location']}. Eligibility: {r['eligibility']}. "
                 f"Source: {r['source']}, verified {r['verified_at']}"
                 + (" (needs confirmation — please call to verify)" if r["needs_confirmation"] else "")
                 for r in s.get("resources", [])]
        return {"answer": "Here are synthetic demo resources that may help:\n" + "\n".join(lines),
                "citations": [{"id": r["id"], "title": r["name"], "source": r["source"],
                               "verified_at": r["verified_at"]} for r in s.get("resources", [])],
                "provider": "resource_tool", "trace": trace + ["compose:resources"]}
    if s["intent"] == "task_proposal":
        return {"answer": "I can add that task, but only after you confirm. Review the proposed task below and tap Confirm to save it.",
                "citations": [], "provider": "task_tool", "trace": trace + ["compose:task_confirmation"]}
    passages = s.get("passages", [])
    if not passages:
        return {"answer": "I don't have approved-source information that answers that confidently, so I won't guess. "
                          "Try asking about discharge instructions, referrals, prior authorization, appointment prep, "
                          "transportation, food assistance, or medical records — or ask your care team.",
                "citations": [], "provider": "insufficient_evidence",
                "trace": trace + ["compose:insufficient_evidence"]}
    # extractive compose (LLM rephrase applied in endpoint when keys present)
    answer = "\n\n".join(p["text"] for p in passages[:2])
    citations = [{"id": p["id"], "title": p["title"], "source": p["source"],
                  "verified_at": p["verified_at"], "score": p["score"]} for p in passages]
    return {"answer": answer, "citations": citations, "provider": "extractive",
            "trace": trace + ["compose:extractive"]}

def faithfulness_check(s: State):
    trace = s["trace"]
    if s.get("provider") == "extractive" and not s.get("citations"):
        return {"answer": "I don't have a source for that, so I won't answer it as fact. Please ask your care team.",
                "provider": "insufficient_evidence", "trace": trace + ["faithfulness:failed_no_citation"]}
    return {"trace": trace + ["faithfulness:passed"]}

def human_confirmation(s: State):
    return {"requires_confirmation": bool(s.get("proposed_tasks")),
            "trace": s["trace"] + [f"human_confirmation:{bool(s.get('proposed_tasks'))}"]}

_graph = StateGraph(State)
for name, fn in [("classify_intent", classify_intent), ("safety_check", safety_check),
                 ("tool_router", tool_router), ("compose", compose),
                 ("faithfulness_check", faithfulness_check), ("human_confirmation", human_confirmation)]:
    _graph.add_node(name, fn)
_graph.add_edge(START, "classify_intent")
for a, b in [("classify_intent","safety_check"),("safety_check","tool_router"),
             ("tool_router","compose"),("compose","faithfulness_check"),
             ("faithfulness_check","human_confirmation"),("human_confirmation",END)]:
    _graph.add_edge(a, b)
AGENT = _graph.compile()

# ---------------- API models ----------------
class Register(BaseModel): email: str; password: str; name: str = "User"; role: str = "patient"
class Login(BaseModel): email: str; password: str
class ChatIn(BaseModel): message: str; conversation_id: Optional[str] = None; document_id: Optional[str] = None
class TaskIn(BaseModel): title: str; due_at: Optional[str] = None; source: str = "user"
class TaskPatch(BaseModel): title: Optional[str] = None; status: Optional[str] = None; due_at: Optional[str] = None
class ApptIn(BaseModel):
    title: str; scheduled_at: str; provider: str = ""; location: str = ""; concerns: str = ""
class FeedbackIn(BaseModel): message_id: str; rating: int; feedback: str = ""
class ConfirmTasks(BaseModel): tasks: list[dict]
class PrefsIn(BaseModel): large_text: Optional[bool] = None; language: Optional[str] = None; reminders: Optional[bool] = None

@app.get("/health")
def health(): return {"status": "ok", "service": "CareBridge AI", "version": "0.1.0",
                      "demo_mode": True, "hipaa_compliant": False}

@app.post("/auth/register")
def register(body: Register):
    if len(body.password) < 8: raise HTTPException(422, "Password must be at least 8 characters")
    if any(u["email"] == body.email.lower() for u in DB["users"].values()):
        raise HTTPException(409, "Email already registered")
    u = make_user(body.email, body.password, body.name, body.role)
    seed_user_data(u); audit(u["id"], "register")
    token = secrets.token_urlsafe(32); DB["tokens"][token] = u["id"]
    return {"token": token, "user": public_user(u)}

@app.post("/auth/login")
def login(body: Login):
    u = next((x for x in DB["users"].values() if x["email"] == body.email.lower()), None)
    if not u: raise HTTPException(401, "Invalid credentials")
    _, h = hash_pw(body.password, u["salt"])
    if not hmac.compare_digest(h, u["password_hash"]): raise HTTPException(401, "Invalid credentials")
    token = secrets.token_urlsafe(32); DB["tokens"][token] = u["id"]
    audit(u["id"], "login")
    return {"token": token, "user": public_user(u)}

@app.get("/users/me")
def me(authorization: Optional[str] = Header(None)): return public_user(auth(authorization))

@app.patch("/users/me/preferences")
def prefs(body: PrefsIn, authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    for k, v in body.model_dump(exclude_none=True).items(): u["preferences"][k] = v
    return public_user(u)

@app.get("/dashboard")
def dashboard(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return {"user": public_user(u),
            "appointments": sorted([a for a in DB["appointments"].values() if a["user_id"]==u["id"]],
                                   key=lambda x: x["scheduled_at"])[:5],
            "open_tasks": [t for t in DB["tasks"].values() if t["user_id"]==u["id"] and t["status"]=="open"][:10],
            "recent_conversations": sorted([c for c in DB["conversations"].values() if c["user_id"]==u["id"]],
                                           key=lambda x: x["created_at"], reverse=True)[:5],
            "documents": [doc_public(d) for d in DB["documents"].values() if d["user_id"]==u["id"]][:5],
            "unread_notifications": sum(1 for n in DB["notifications"].values()
                                         if n["user_id"]==u["id"] and not n["read_at"])}

@app.post("/chat/messages")
async def chat(body: ChatIn, authorization: Optional[str] = Header(None)):
    u = auth(authorization); METRICS["chat_requests"] += 1
    conv_id = body.conversation_id
    if conv_id:
        own("conversations", conv_id, u)
    else:
        conv_id = uid()
        DB["conversations"][conv_id] = {"id": conv_id, "user_id": u["id"],
            "title": body.message[:60], "created_at": now()}
    result = AGENT.invoke({"user_id": u["id"], "message": body.message,
                           "document_id": body.document_id or "", "trace": []})
    answer, provider = result["answer"], result.get("provider", "extractive")
    if provider == "extractive" and result.get("passages"):
        llm_text, llm_provider = await llm_rephrase(body.message, result["passages"])
        if llm_text: answer, provider = llm_text, llm_provider
    msg = {"id": uid(), "conversation_id": conv_id, "user_id": u["id"], "role": "assistant",
           "content": answer, "citations": result.get("citations", []), "created_at": now()}
    DB["messages"][msg["id"]] = msg
    audit(u["id"], "chat", result.get("intent", ""))
    return {"conversation_id": conv_id, "message_id": msg["id"], "answer": answer,
            "citations": result.get("citations", []), "intent": result.get("intent"),
            "safety": result.get("safety"), "provider": provider,
            "proposed_tasks": result.get("proposed_tasks", []),
            "requires_confirmation": result.get("requires_confirmation", False),
            "resources": result.get("resources", []), "agent_trace": result.get("trace", [])}

@app.get("/chat/conversations")
def conversations(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return sorted([c for c in DB["conversations"].values() if c["user_id"]==u["id"]],
                  key=lambda x: x["created_at"], reverse=True)

@app.get("/chat/conversations/{conv_id}")
def conversation(conv_id: str, authorization: Optional[str] = Header(None)):
    u = auth(authorization); c = own("conversations", conv_id, u)
    msgs = sorted([m for m in DB["messages"].values() if m["conversation_id"]==conv_id],
                  key=lambda x: x["created_at"])
    return {**c, "messages": msgs}

@app.post("/feedback")
def feedback(body: FeedbackIn, authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    f = {"id": uid(), "user_id": u["id"], **body.model_dump(), "created_at": now()}
    DB["feedback"][f["id"]] = f; return f

# documents
def doc_public(d):
    return {k: d[k] for k in ["id","filename","status","created_at","page_count",
                              "injection_flagged","summary","proposed_tasks"] if k in d}

def extract_pages(filename, data):
    if filename.lower().endswith(".pdf"):
        if PdfReader is None: raise ValueError("PDF parser unavailable")
        reader = PdfReader(io.BytesIO(data))
        return [(p.extract_text() or "") for p in reader.pages]
    return [data.decode("utf-8", errors="replace")]

TASK_HINTS = ["follow up","follow-up","call ","schedule","appointment","bring ","pick up","refill","check "]
def propose_tasks(pages):
    out = []
    for i, page in enumerate(pages):
        for line in re.split(r"[\n.;]", page):
            line = line.strip()
            if 12 < len(line) < 160 and any(h in line.lower() for h in TASK_HINTS):
                out.append({"title": line[0].upper()+line[1:], "source_page": i+1,
                            "source": "document_proposal"})
    seen, uniq = set(), []
    for t in out:
        if t["title"].lower() not in seen: seen.add(t["title"].lower()); uniq.append(t)
    return uniq[:8]

@app.post("/documents/upload")
async def upload(file: UploadFile = File(...), authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    if not file.filename.lower().endswith((".pdf",".txt",".md")):
        raise HTTPException(415, "Only PDF, TXT, or MD documents are supported")
    data = await file.read()
    if len(data) > 10*1024*1024: raise HTTPException(413, "File exceeds 10 MB")
    doc = {"id": uid(), "user_id": u["id"], "filename": file.filename, "status": "processing",
           "created_at": now(), "pages": [], "page_count": 0, "injection_flagged": False,
           "summary": None, "proposed_tasks": []}
    DB["documents"][doc["id"]] = doc
    try:
        pages = extract_pages(file.filename, data)
        clean_pages, flagged = [], False
        for p in pages:
            c, f = sanitize_untrusted(p); clean_pages.append(c); flagged = flagged or f
        doc.update({"pages": clean_pages, "page_count": len(clean_pages),
                    "injection_flagged": flagged, "status": "completed"})
    except Exception as e:
        doc.update({"status": "failed", "error": str(e)[:200]})
    audit(u["id"], "document_upload", doc["status"])
    notify(u["id"], f"Document '{file.filename}' processing {doc['status']}.")
    return doc_public(doc)

@app.get("/documents")
def documents(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return [doc_public(d) for d in DB["documents"].values() if d["user_id"]==u["id"]]

@app.get("/documents/{doc_id}")
def document(doc_id: str, authorization: Optional[str] = Header(None)):
    u = auth(authorization); d = own("documents", doc_id, u)
    return {**doc_public(d), "pages": [{"page": i+1, "text": p[:4000]} for i, p in enumerate(d["pages"])]}

@app.post("/documents/{doc_id}/summarize")
def summarize(doc_id: str, authorization: Optional[str] = Header(None)):
    u = auth(authorization); d = own("documents", doc_id, u)
    if d["status"] != "completed": raise HTTPException(409, f"Document status is {d['status']}")
    sentences = []
    for i, page in enumerate(d["pages"]):
        for s in re.split(r"(?<=[.!?])\s+", page.replace("\n", " ")):
            s = s.strip()
            if len(s) > 30: sentences.append((s, i+1))
    summary = [{"text": s, "page": p} for s, p in sentences[:6]]
    d["summary"] = summary
    d["proposed_tasks"] = propose_tasks(d["pages"])
    return {"document_id": doc_id, "summary": summary, "proposed_tasks": d["proposed_tasks"],
            "requires_confirmation": True,
            "note": "Proposed tasks are NOT saved until you confirm. Compare this summary with the original document; "
                    "contact your care team about unclear or conflicting instructions."}

@app.post("/tasks/confirm")
def confirm_tasks(body: ConfirmTasks, authorization: Optional[str] = Header(None)):
    u = auth(authorization); created = []
    for t in body.tasks:
        title = str(t.get("title", "")).strip()
        if not title: continue
        task = {"id": uid(), "user_id": u["id"], "title": title[:200], "status": "open",
                "due_at": t.get("due_at"), "source": t.get("source", "confirmed_proposal"),
                "source_page": t.get("source_page"), "created_at": now()}
        DB["tasks"][task["id"]] = task; created.append(task)
    audit(u["id"], "tasks_confirmed", str(len(created)))
    return {"created": created}

@app.get("/resources/search")
def resources(q: str = "", category: str = ""):
    return {"results": search_resources(q, category),
            "note": "Synthetic demo directory. Verify details with the provider."}

@app.get("/resources/{resource_id}")
def resource(resource_id: str):
    r = next((x for x in RESOURCES if x["id"] == resource_id), None)
    if not r: raise HTTPException(404, "Resource not found")
    return r

@app.post("/appointments")
def create_appt(body: ApptIn, authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    a = {"id": uid(), "user_id": u["id"], "status": "scheduled", "created_at": now(), **body.model_dump()}
    DB["appointments"][a["id"]] = a; notify(u["id"], f"Appointment added: {a['title']}")
    return a

@app.get("/appointments")
def appointments(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return sorted([a for a in DB["appointments"].values() if a["user_id"]==u["id"]],
                  key=lambda x: x["scheduled_at"])

@app.post("/appointments/{appt_id}/prep")
def prep(appt_id: str, authorization: Optional[str] = Header(None)):
    u = auth(authorization); a = own("appointments", appt_id, u)
    concerns = a.get("concerns") or "your main concern"
    questions = [f"What should I know about {concerns}?",
                 "What tests or next steps do you recommend, and why?",
                 "When and how will I get results?",
                 "Who do I call if symptoms change or instructions are unclear?",
                 "Can you review my medication list with me?"]
    checklist = ["Photo ID", "Insurance card", "Current medication list",
                 "Top 3 concerns written down", "Discharge or referral paperwork"]
    passages = retrieve("preparing appointment medication list insurance", KB, k=2)
    return {"appointment": a, "suggested_questions": questions, "checklist": checklist,
            "citations": [{"id": p["id"], "title": p["title"], "source": p["source"]} for p in passages]}

@app.post("/tasks")
def create_task(body: TaskIn, authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    t = {"id": uid(), "user_id": u["id"], "status": "open", "created_at": now(), **body.model_dump()}
    DB["tasks"][t["id"]] = t; return t

@app.get("/tasks")
def tasks(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return sorted([t for t in DB["tasks"].values() if t["user_id"]==u["id"]], key=lambda x: x["created_at"])

@app.patch("/tasks/{task_id}")
def patch_task(task_id: str, body: TaskPatch, authorization: Optional[str] = Header(None)):
    u = auth(authorization); t = own("tasks", task_id, u)
    for k, v in body.model_dump(exclude_none=True).items(): t[k] = v
    return t

@app.delete("/tasks/{task_id}")
def delete_task(task_id: str, confirm: bool = Query(False), authorization: Optional[str] = Header(None)):
    u = auth(authorization); t = own("tasks", task_id, u)
    if not confirm: raise HTTPException(400, "Deletion requires confirm=true (user confirmation)")
    del DB["tasks"][task_id]; audit(u["id"], "task_deleted")
    return {"deleted": task_id}

@app.get("/notifications")
def notifications(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return sorted([n for n in DB["notifications"].values() if n["user_id"]==u["id"]],
                  key=lambda x: x["created_at"], reverse=True)

@app.post("/notifications/{notif_id}/read")
def read_notif(notif_id: str, authorization: Optional[str] = Header(None)):
    u = auth(authorization); n = own("notifications", notif_id, u)
    n["read_at"] = now(); return n

@app.get("/metrics")
def metrics(): return {"counters": dict(METRICS), "users": len(DB["users"]),
                       "conversations": len(DB["conversations"]), "documents": len(DB["documents"])}

@app.get("/audit")
def audit_log(authorization: Optional[str] = Header(None)):
    u = auth(authorization)
    return [a for a in DB["audit"].values() if a["user_id"]==u["id"]][-50:]
