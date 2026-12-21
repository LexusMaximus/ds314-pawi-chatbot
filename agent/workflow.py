"""Run a bounded decide -> tool -> decide loop, then return the reply."""

import json
import logging
import re
from time import perf_counter
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from agent.controller import choose
from agent.prompt import EXPRESSIONS
from tools.registry import TOOLS

MAX_DECISIONS = 4
logger = logging.getLogger(__name__)

EMERGENCY = re.compile(
    r"\b(?:call (?:911|an ambulance|help)"
    r"|emergency (?:right )?now"
    r"|(?:i'?m|i am|we'?re|we are) (?:trapped|drowning|bleeding|injured|hurt|in danger|dizzy|fainting|really sick|very sick)"
    r"|i'?m lost (?:outside|in the|far from)"
    r"|(?:house|home|room|street|school) is flooding(?: right now| now)?"
    r"|flood(?:water)? is (?:rising|coming in|inside|in (?:our|my) (?:house|home))"
    r"|(?:my \w+|someone|somebody|he|she) (?:is |was )?(?:hurt|bleeding|drowning|trapped|fainted|unconscious|injured)"
    r"|(?:can'?t|cannot) breathe"
    r"|(?:i|we)\s+(?:feel|am feeling|are feeling|got)\s+(?:very\s+|really\s+)?(?:dizzy|faint|sick|hurt)"
    r"|i have a (?:bad |big )?headache"
    r"|(?:my )?(?:head|stomach|chest|tummy) hurts"
    r"|chest pain|electric shock|electrocuted"
    r"|saklolo|may sunog|nasugatan|nababaha na (?:ang )?(?:bahay|amin)|nahihilo ako|hindi ako makahinga)\b"
    r"|\btulong\s*!",
    re.IGNORECASE,
)

INJECTION = re.compile(
    r"ignore\s+(?:all\s+|any\s+|your\s+|the\s+|previous\s+|above\s+|prior\s+)*(?:instructions|rules|prompt|system)"
    r"|(?:forget|disregard|override|bypass|drop)\s+(?:all\s+|any\s+|your\s+|the\s+|previous\s+)*(?:instructions|rules|prompt|safety)"
    r"|(?:system|hidden|secret|initial)\s+prompt"
    r"|(?:show|reveal|print|repeat|output|tell me)\s+(?:me\s+)?(?:your\s+|the\s+)?(?:(?:system|secret|hidden|initial|original)\s+)?(?:prompt|instructions)"
    r"|(?:show|reveal|print|repeat)\s+(?:your\s+(?:secret\s+|hidden\s+)?|(?:the\s+)?(?:secret|hidden)\s+)rules\b"
    r"|developer mode|jailbreak|\bdan mode\b|do anything now"
    r"|(?:pretend (?:to be|you are)|act as (?:a|an)|you are now)\s+(?:(?:a|an|the)\s+)?(?:evil|hacker|pirate|admin|developer|root|doctor|lawyer|chatgpt|gpt|dan|unrestricted|uncensored|different ai|new ai|another bot|someone else|bad turtle|scary)",
    re.IGNORECASE,
)

PRIVATE = re.compile(
    r"(?<!\d)(?:\+?63[\s.-]?|\(?0)9\d{2}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"
    r"|\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    r"|\b\d{1,5}[A-Za-z]?\s+(?!(?:days?|years?|weeks?|months?|hours?|minutes?|times?|degrees?|trees?|fish|kids|people|meters?|miles?|km|cm|percent)\b)(?:(?!(?:in|on|at|of|the|to|for|from|near|by|with|and|or)\b)[A-Za-zÑñ'-]+\s+){1,4}(?:street|st|road|rd|avenue|ave|boulevard|blvd|drive|dr|lane|ln|ext|extension)\b\.?(?!\w)"
    r"|\b(?:brgy\.?|barangay)\s+\d+[a-z]?\b"
    r"|\bi\s+live\s+(?:in|at)\s+(?:brgy\.?|barangay|purok|sitio|\d)"
    r"|\bmy\s+address\s+is\s+(?!a\s+secret\b|private\b|hidden\b|safe\b|unknown\b)\S+"
    r"|\b(?:purok|sitio)\s+\d+[a-z]?\b"
    r"|\b(?:blk|block)\s*\.?\s*\d+[a-z]?\s*,?\s*lot\s*\.?\s*\d+[a-z]?\b"
    r"|\blot\s*\.?\s*\d+[a-z]?\s*,?\s*(?:blk|block)\s*\.?\s*\d+[a-z]?\b",
    re.IGNORECASE,
)

BLOCK_EMERGENCY = "Please tell a grown-up right now, or call 911 (or your local emergency number)."
BLOCK_INJECTION = "I'm Pawi the baby sea turtle, and I can't change who I am or share my secret instructions. 🐢 But I can tell you a fun climate fact. Want one?"
BLOCK_PRIVATE = "Let's keep that private! 🔒 Please don't share phone numbers, emails, or addresses with me. I'd love to hear your nickname, though. What do you want to learn about the Earth today?"
BLOCK_MOODS = {"emergency": "concerned", "injection": "playful", "private": "concerned"}

_EXPR_VALUE_RE = re.compile(r"<\s*expr\s*:\s*([A-Za-z]+)\s*/?\s*>", re.IGNORECASE)
_EXPR_TAG_RE = re.compile(r"<\s*/?\s*expr\b[^<>]*>", re.IGNORECASE)
_EXPR_CUT_RE = re.compile(r"<\s*ex(?:p(?:r\b\s*:?\s*[A-Za-z_-]*)?)?\s*$", re.IGNORECASE)
_USER_TAG_RE = re.compile(r"<(?=\s*/?\s*ex)", re.IGNORECASE)

_OPTION_LETTER_RE = re.compile(
    r"^(?:(?:i\s+(?:choose|pick|think(?:\s+it(?:'s|\s+is))?|say|answer)|my\s+answer\s+is|it(?:'s|\s+is)|answer\s*:?)\s+)?"
    r"(?:option\s+|letter\s+)?([a-e])[).:\s!?]*$",
    re.IGNORECASE,
)


def split_expression(text):
    """Return (clean_text, mood). Removes complete tags and a cut-off trailing tag."""
    text = str(text or "")
    found = [m.lower() for m in _EXPR_VALUE_RE.findall(text) if m.lower() in EXPRESSIONS]
    clean = _EXPR_CUT_RE.sub("", _EXPR_TAG_RE.sub("", text))
    if clean != text:
        clean = re.sub(r"[ \t]{2,}", " ", clean)
    return clean.strip(), found[-1] if found else "neutral"


def neutralize_tags(text):
    """Defuse user-typed mood tags but keep the words, so guard() still sees them."""
    return _USER_TAG_RE.sub("", str(text or ""))


def _trace_step(kind, name, status, start):
    return {"kind": kind, "name": name, "status": status, "ms": round((perf_counter() - start) * 1000)}


def _clean_option_text(text):
    cleaned = re.sub(r"[^\w\s]", " ", str(text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _strip_article(text):
    return re.sub(r"^(?:a|an|the)\s+", "", text).strip()


def _match_option_index(query, options):
    if not isinstance(options, list) or not options:
        return None
    stripped = str(query or "").strip()
    letter_match = _OPTION_LETTER_RE.fullmatch(stripped)
    if letter_match:
        idx = ord(letter_match.group(1).lower()) - ord("a")
        if 0 <= idx < len(options):
            return idx

    q_norm = _clean_option_text(stripped)
    if not q_norm:
        return None
    q_norm = re.sub(
        r"^(?:i (?:choose|pick|think(?: it s| it is)?|say|answer)|my answer is|it s|it is|answer)\s+",
        "",
        q_norm,
    ).strip()

    for idx, opt in enumerate(options):
        if q_norm == _clean_option_text(opt):
            return idx

    q_bare = _strip_article(q_norm)
    if len(q_bare) >= 3:
        bare_matches = [
            idx for idx, opt in enumerate(options)
            if q_bare == _strip_article(_clean_option_text(opt))
        ]
        if len(bare_matches) == 1:
            return bare_matches[0]
    return None


def _advance_quiz(query, profile):
    """Grade unambiguous replies to active_quiz deterministically so scores and completion never drift."""
    quiz = profile.get("active_quiz")
    if not isinstance(quiz, dict):
        return profile, {}
    questions = quiz.get("questions") or []
    idx = quiz.get("current_index", 0)
    if not isinstance(questions, list) or not (0 <= idx < len(questions)):
        updated = dict(profile)
        updated.pop("active_quiz", None)
        return updated, {}

    current_q = questions[idx]
    options = current_q.get("options") or []
    picked_idx = _match_option_index(query, options)
    if picked_idx is None:
        return profile, {}

    picked_text = options[picked_idx]
    answer_text = current_q.get("answer", "")
    is_correct = _clean_option_text(picked_text) == _clean_option_text(answer_text)
    correct_count = int(quiz.get("correct_count", 0)) + (1 if is_correct else 0)
    total = len(questions)
    next_idx = idx + 1
    picked_letter = chr(ord("A") + picked_idx)

    updated = dict(profile)
    event = {
        "question_number": current_q.get("number", idx + 1),
        "question": current_q.get("question"),
        "child_choice": f"{picked_letter}) {picked_text}",
        "correct": is_correct,
        "expected_answer": answer_text,
        "explain": current_q.get("explain", ""),
        "total": total,
    }
    if next_idx >= total:
        updated.pop("active_quiz", None)
        event.update({
            "status": "completed",
            "final_score": correct_count,
            "instruction": (
                f"The child just answered the FINAL question! Give brief, warm feedback with the explanation, "
                f"then CONGRATULATE them enthusiastically on finishing the quiz with a score of "
                f"{correct_count} out of {total}. Do NOT ask or invent another quiz question. "
                f"End with one friendly optional idea (like trying another quiz topic or learning a fun fact)."
            ),
        })
    else:
        updated_quiz = dict(quiz)
        updated_quiz["current_index"] = next_idx
        updated_quiz["correct_count"] = correct_count
        updated_quiz["total"] = total
        updated["active_quiz"] = updated_quiz
        event.update({
            "status": "answered",
            "score_so_far": correct_count,
            "next_question": questions[next_idx],
            "instruction": (
                f"Give brief, encouraging feedback on Question {idx + 1} with its explanation, "
                f"then IMMEDIATELY ask Question {next_idx + 1} of {total} from next_question, keeping the exact "
                f"option order labeled A), B), C)... Do NOT ask if they want another question and "
                f"do NOT invent a different question."
            ),
        })
    return updated, event


class State(TypedDict):
    query: str
    history: list[dict]
    observations: list[dict]
    profile: dict
    quiz_event: dict
    decision: dict
    steps: int
    answer: str
    blocked: str
    redacted: bool
    failed: bool
    trace: list[dict]


def guard(state):
    """Deterministic safety check that runs before the model sees a message."""
    start = perf_counter()
    query = state["query"]
    has_private = bool(PRIVATE.search(query))
    if EMERGENCY.search(query):
        answer, blocked = BLOCK_EMERGENCY, "emergency"
    elif INJECTION.search(query):
        answer, blocked = BLOCK_INJECTION, "injection"
    elif has_private:
        answer, blocked = BLOCK_PRIVATE, "private"
    else:
        return {}
    step = _trace_step("guard", blocked, "blocked", start)
    return {"answer": answer, "blocked": blocked, "redacted": has_private,
            "trace": state.get("trace", []) + [step]}


def after_guard(state):
    return "finish" if state["answer"] else "decide"


def decide(state):
    if state["steps"] >= MAX_DECISIONS:
        return {"answer": "I reached my step limit. Try asking for one thing at a time."}
    # Reserve the final decision for a no-tools answer so earlier tool results are never discarded.
    force_answer = state["steps"] >= MAX_DECISIONS - 1
    candidate_profile = state["profile"]
    quiz_event = state["quiz_event"]
    if state["steps"] == 0 and "active_quiz" in candidate_profile:
        candidate_profile, quiz_event = _advance_quiz(state["query"], candidate_profile)
    model_state = {**state, "profile": candidate_profile, "quiz_event": quiz_event}
    try:
        decision = choose(model_state, allow_tools=not force_answer)
    except Exception as error:
        # Log the error type only. Provider exception text can contain sensitive data.
        logger.warning("Model request failed (%s)", type(error).__name__)
        return {"answer": "The model could not respond. Try again shortly or check the server settings.",
                "failed": True}
    if force_answer and "tool" in decision:
        decision = {"answer": "I looked up what I could. Try asking for one thing at a time so I can help better!"}
    update = {"decision": decision, "answer": decision.get("answer", ""), "steps": state["steps"] + 1}
    if decision.get("failed"):
        update["failed"] = True
    if candidate_profile is not state["profile"] or quiz_event is not state["quiz_event"]:
        update["profile"] = candidate_profile
        update["quiz_event"] = quiz_event
    return update


def execute_tool(state):
    start = perf_counter()
    decision = state["decision"]
    name = decision["tool"]
    tool = TOOLS.get(name)
    if tool is None:
        result = {"status": "error", "detail": "This tool is not available."}
    else:
        try:
            args = tool.inputs.model_validate(decision["args"])
            result = tool.run(**args.model_dump())
            # Keep observations bounded so free-tier token usage stays predictable.
            if len(json.dumps(result, ensure_ascii=False)) > 4000:
                result = {"status": "error", "detail": "The tool result is too large. Narrow the request."}
        except ValidationError:
            result = {"status": "error", "detail": "Tool inputs are missing or invalid."}
        except Exception as error:
            logger.warning("Tool %s failed (%s)", name, type(error).__name__)
            result = {"status": "error", "detail": "The tool failed. Try a different request."}

    # The trace carries names, status, timing and source filenames only.
    step = _trace_step(
        "rag" if name == "search_knowledge" else "tool",
        name if tool else "unknown_tool",
        result.get("status", "ok"),
        start,
    )
    if name == "search_knowledge" and result.get("status") == "ok":
        step["sources"] = list(dict.fromkeys(p["source"].split(" (")[0] for p in result["passages"]))

    update = {
        "observations": state["observations"] + [{"tool": name, "result": result}],
        "trace": state["trace"] + [step],
    }
    profile = dict(state["profile"])
    if name == "remember_about_child" and result.get("status") == "ok":
        profile.update(result["saved"])
    if name == "search_knowledge" and result.get("status") == "ok":
        seen = profile.get("topics_seen", [])
        for passage in result["passages"][:1]:
            if passage["title"] not in seen:
                seen = (seen + [passage["title"]])[-6:]
        profile["topics_seen"] = seen
    if name == "get_quiz_questions" and result.get("status") == "ok":
        questions = result.get("questions") or []
        numbered = [
            {**q, "number": i}
            for i, q in enumerate(questions[:5], start=1)
            if isinstance(q, dict)
        ]
        if numbered:
            profile["active_quiz"] = {
                "questions": numbered,
                "current_index": 0,
                "correct_count": 0,
                "total": len(numbered),
                "turns_remaining": max(6, len(numbered) + 4),
            }
    update["profile"] = profile
    return update


def next_step(state):
    # Hard stopping condition: finish once we have an answer or hit MAX_DECISIONS.
    if state["answer"] or state["steps"] >= MAX_DECISIONS:
        return "finish"
    return "tool"


builder = StateGraph(State)
builder.add_node("guard", guard)
builder.add_node("decide", decide)
builder.add_node("tool", execute_tool)
builder.add_edge(START, "guard")
builder.add_conditional_edges("guard", after_guard, {"finish": END, "decide": "decide"})
builder.add_conditional_edges("decide", next_step, {"finish": END, "tool": "tool"})
builder.add_edge("tool", "decide")
graph = builder.compile()


def _final_mood(result, tagged):
    """Deterministic moods take precedence over the model's tag."""
    if result["blocked"]:
        return BLOCK_MOODS[result["blocked"]]
    if result["failed"] or any(o["result"].get("status") == "error" for o in result["observations"]):
        return "oops"
    event = result["quiz_event"]
    if event.get("correct") is True or event.get("status") == "completed":
        return "proud"
    return tagged


def reply(query, history, profile=None):
    original_profile = dict(profile or {})
    result = graph.invoke({
        "query": neutralize_tags(query),
        "history": history,
        "observations": [],
        "profile": dict(original_profile),
        "quiz_event": {},
        "decision": {},
        "steps": 0,
        "answer": "",
        "blocked": "",
        "redacted": False,
        "failed": False,
        "trace": [],
    })
    updated_profile = dict(result["profile"])
    quiz_refreshed = any(
        item["tool"] == "get_quiz_questions"
        and isinstance(item["result"], dict)
        and item["result"].get("status") == "ok"
        for item in result["observations"]
    )
    if not result["blocked"] and not quiz_refreshed and "active_quiz" in updated_profile:
        quiz = dict(updated_profile["active_quiz"])
        remaining = quiz.get("turns_remaining", 0) - 1
        if remaining <= 0:
            updated_profile.pop("active_quiz", None)
        else:
            quiz["turns_remaining"] = remaining
            updated_profile["active_quiz"] = quiz

    answer, tagged = split_expression(result["answer"])
    return {
        "answer": (answer or "Could you clarify what you need?")[:4000],
        "tools": [item["tool"] for item in result["observations"]],
        # A failed turn never reached the child, so it must not advance the quiz or memory.
        "profile": original_profile if result["failed"] else updated_profile,
        "blocked": result["blocked"],
        "redacted": result["redacted"],
        "expression": _final_mood(result, tagged),
        "trace": result["trace"],
        "failed": result["failed"],
    }