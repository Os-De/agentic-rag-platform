"""Query analysis parsing — pure functions, unit-testable without an LLM.

The analyzer LLM (see ANALYZER_PROMPT) must return JSON. Small local models
sometimes wrap it in code fences or chatter, so parsing is defensive: on any
failure we fall back to the original query untouched — the pipeline never breaks
because analysis failed.
"""

import json
import re
from dataclasses import asdict, dataclass

ROUTES = ("retrieve", "direct")


@dataclass
class QueryAnalysis:
    original_question: str
    corrected_query: str
    was_corrected: bool = False
    wants_latest_phase: bool = False
    route: str = "retrieve"  # "retrieve" = search documents | "direct" = small talk

    def to_dict(self) -> dict:
        return asdict(self)


# The "direct" route answers without documents, so a wrong verdict there means an
# ungrounded answer. Weak models do say "direct" for real questions; these checks veto it.
_ASKS_SOMETHING = re.compile(
    r"[?\u061f]|^\W*(what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did"
    r"|can|could|should|tell|explain|list|show|describe|give|find|summari[sz]e|compare|define"
    r"|\u0645\u0627|\u0645\u0627\u0630\u0627|\u0645\u0646|\u0643\u064a\u0641|\u0645\u062a\u0649"
    r"|\u0623\u064a\u0646|\u0627\u064a\u0646|\u0644\u0645\u0627\u0630\u0627|\u0647\u0644"
    r"|\u0627\u0634\u0631\u062d)\b",
    re.IGNORECASE,
)
_ABOUT_THE_ASSISTANT = re.compile(
    r"^\W*(who|what) are you\W*$|^\W*how are you( (today|doing))?\W*$"
    r"|^\W*what can you do\W*$|^\W*(can|could) you help( me)?\W*$"
    r"|^\W*(\u0645\u0646 \u0623?\u0627?\u0646\u062a"
    r"|\u0643\u064a\u0641 \u062d\u0627\u0644\u0643)\W*$",
    re.IGNORECASE,
)
_SMALL_TALK_MAX_WORDS = 8


def is_small_talk(text: str) -> bool:
    """True only for text that is safe to answer without documents. When in doubt it
    returns False: retrieval then finds nothing and the answer is an honest "don't know"."""
    if _ABOUT_THE_ASSISTANT.search(text):
        return True
    return len(text.split()) <= _SMALL_TALK_MAX_WORDS and not _ASKS_SOMETHING.search(text)


_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def parse_analysis(raw: str, original_question: str) -> QueryAnalysis:
    """Extract the analyzer's JSON verdict; fall back to a no-op analysis."""
    fallback = QueryAnalysis(
        original_question=original_question, corrected_query=original_question
    )
    match = _JSON_RE.search(raw or "")
    if not match:
        return fallback
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return fallback

    corrected = str(data.get("corrected_query") or "").strip()
    if not corrected:
        corrected = original_question

    was_corrected = bool(data.get("was_corrected")) and corrected != original_question
    route = str(data.get("route") or "retrieve").strip().lower()
    if route not in ROUTES or (route == "direct" and not is_small_talk(original_question)):
        route = "retrieve"
    return QueryAnalysis(
        original_question=original_question,
        corrected_query=corrected,
        was_corrected=was_corrected,
        wants_latest_phase=bool(data.get("wants_latest_phase")),
        route=route,
    )
