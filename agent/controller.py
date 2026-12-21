"""Ask the model what to do next. Only the workflow executes tools."""

import json
import logging
import os
from functools import lru_cache
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from langchain_google_genai import ChatGoogleGenerativeAI

from agent.prompt import SYSTEM_PROMPT
from tools.registry import TOOLS

logger = logging.getLogger(__name__)
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-4o-mini"
UNAVAILABLE = "Pawi can't think right now. Please ask a grown-up to check the app settings."


def _google_api_errors():
    """Collect Google/Gemini API exception classes available in the installed SDK versions."""
    errors = []
    try:
        from google.api_core.exceptions import GoogleAPIError
        errors.append(GoogleAPIError)
    except ImportError:
        pass
    try:
        from google.genai.errors import APIError as GenAIAPIError
        errors.append(GenAIAPIError)
    except ImportError:
        pass
    try:
        from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError
        errors.append(ChatGoogleGenerativeAIError)
    except ImportError:
        pass
    return tuple(errors)


def _is_google_api_error(error):
    google_errors = _google_api_errors()
    if not google_errors:
        return False
    seen = set()
    current = error
    while current is not None and id(current) not in seen:
        if isinstance(current, google_errors):
            return True
        seen.add(id(current))
        current = current.__cause__
    return False


@lru_cache(maxsize=1)
def _base_model():
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("Set GEMINI_API_KEY in .env.")
    return ChatGoogleGenerativeAI(
        model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite"),
        api_key=key,
        max_retries=0,
        timeout=25,
        max_output_tokens=800,
    )


@lru_cache(maxsize=1)
def _tool_model():
    llm = _base_model()
    if TOOLS:
        return llm.bind_tools([tool.declaration(name) for name, tool in TOOLS.items()])
    return llm


def model(allow_tools=True):
    return _tool_model() if allow_tools else _base_model()


def _extract_text(content):
    if isinstance(content, list):
        content = "\n".join(
            block["text"] for block in content
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        )
    return str(content or "").strip()


def _openrouter_tools():
    return [
        {"type": "function", "function": tool.declaration(name)}
        for name, tool in TOOLS.items()
    ]


def _choose_openrouter(data, api_key, *, allow_tools=True):
    payload = {
        "model": os.getenv("OPENROUTER_MODEL", "").strip() or DEFAULT_OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ],
        "max_tokens": 800,
    }
    if allow_tools and TOOLS:
        payload["tools"] = _openrouter_tools()
        payload["tool_choice"] = "auto"

    req = Request(
        OPENROUTER_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Title": "Pawi the Climate Pawikan",
        },
        method="POST",
    )
    with urlopen(req, timeout=25) as resp:
        body = json.load(resp)

    choices = body.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return {"answer": "Could you clarify what you need?"}
    message = choices[0].get("message") or {}
    tool_calls = message.get("tool_calls") or []

    if allow_tools and tool_calls:
        call = tool_calls[0]
        func = call.get("function") or {}
        name = func.get("name")
        raw_args = func.get("arguments")
        try:
            args = json.loads(raw_args or "{}") if isinstance(raw_args, str) or raw_args is None else raw_args
        except (ValueError, TypeError):
            return {"answer": "I couldn't read the tool request. Please rephrase your question."}
        if not name or not isinstance(args, dict):
            return {"answer": "I couldn't read the tool request. Please rephrase your question."}
        return {"tool": name, "args": args}

    return {"answer": _extract_text(message.get("content")) or "Could you clarify what you need?"}


def choose(state, *, allow_tools=True):
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not gemini_key and not openrouter_key:
        return {"answer": UNAVAILABLE, "failed": True}

    # Keep active quiz state separated from the child's personal profile snapshot.
    raw_profile = dict(state.get("profile") or {})
    active_quiz = raw_profile.pop("active_quiz", None)
    quiz_event = state.get("quiz_event") or None
    quiz_just_fetched = any(
        obs.get("tool") == "get_quiz_questions"
        and isinstance(obs.get("result"), dict)
        and obs["result"].get("status") == "ok"
        for obs in state["observations"]
    )

    # Observations belong to this turn only; quiz_event/active_quiz guide multi-turn quizzes.
    data = {
        "query": state["query"],
        "history": state["history"],
        "observations": state["observations"],
        "profile": raw_profile,
    }
    if quiz_event and not quiz_just_fetched:
        data["quiz_event"] = quiz_event
    elif active_quiz and not quiz_just_fetched:
        questions = active_quiz.get("questions") or []
        idx = active_quiz.get("current_index", 0)
        if isinstance(questions, list) and 0 <= idx < len(questions):
            data["active_quiz"] = {
                "current_question_number": idx + 1,
                "total": len(questions),
                "score_so_far": active_quiz.get("correct_count", 0),
                "current_question": questions[idx],
            }
    if not allow_tools:
        data["final_step_note"] = (
            "Tool limit reached for this turn. Answer the child now using only the data above. "
            "If something is still missing, say so kindly and honestly."
        )

    # OpenRouter-only setup: no Gemini key, so call OpenRouter directly.
    if not gemini_key:
        return _choose_openrouter(data, openrouter_key, allow_tools=allow_tools)

    try:
        response = model(allow_tools=allow_tools).invoke([
            ("system", SYSTEM_PROMPT),
            ("human", json.dumps(data, ensure_ascii=False)),
        ])
    except Exception as error:
        if not openrouter_key or not _is_google_api_error(error):
            raise
        logger.warning("Gemini request failed (%s); falling back to OpenRouter.", type(error).__name__)
        try:
            return _choose_openrouter(data, openrouter_key, allow_tools=allow_tools)
        except HTTPError as fallback_error:
            logger.warning("OpenRouter fallback failed (HTTP %s).", fallback_error.code)
            fallback_error.close()
            raise error from None
        except (URLError, TimeoutError, ValueError, KeyError, OSError) as fallback_error:
            logger.warning("OpenRouter fallback failed (%s).", type(fallback_error).__name__)
            raise error from None

    if allow_tools and response.tool_calls:
        # The graph runs one action per decision and sends its result back.
        call = response.tool_calls[0]
        return {"tool": call["name"], "args": call["args"]}
    if allow_tools and getattr(response, "invalid_tool_calls", None):
        return {"answer": "I couldn't read the tool request. Please rephrase your question."}
    return {"answer": _extract_text(response.content) or "Could you clarify what you need?"}