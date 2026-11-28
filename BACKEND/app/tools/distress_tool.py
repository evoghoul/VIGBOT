import logging
import re
import unicodedata
from typing import Dict, Any, List, Tuple
from app.database import DataRepository, DatabaseSession

logger = logging.getLogger(__name__)

# Exported for backward compatibility with callers inspecting keyword list
DISTRESS_KEYWORDS: List[str] = [
    "can't handle this", "cant handle this", "cannot handle this",
    "handle this anymore", "don't think i can handle", "dont think i can handle",
    "want to give up", "feel like giving up", "feel hopeless", "feeling hopeless",
    "suicide", "suicidal", "end my life", "ending my life",
    "i want to end my life", "feel like ending my life",
    "can't take it anymore", "cant take it anymore", "cannot take it anymore",
    "can't take this anymore", "cant take this anymore", "cannot take this anymore",
    "kill myself", "hate my life", "overwhelmed and crying", "too much stress to survive",
    "panic attack", "no reason to live", "ending it all", "end it all", "better off dead",
    "better off without me", "want to disappear", "want everything to end",
]

# Benign academic / colloquial idioms stripped before matching so common student
# stress phrases ("studying", "exam is killing me", "never giving up") stay on distress_support.
_BENIGN_IDIOM_PATTERNS: List[re.Pattern] = [
    re.compile(r"\b(?:this|the|these|that|my)\s+(?:exam|exams|test|assignment|assignments|course|subject|calculus|paper|viv[ae])\s+(?:is|are)\s+killing\s+me\b", re.I),
    re.compile(r"\bdying\s+(?:of|with)\s+(?:boredom|laughter|curiosity|embarrassment|tension)\b", re.I),
    re.compile(r"\bdying\s+to\s+(?:know|see|hear|meet|find|get|try|check)\b", re.I),
    re.compile(r"\b(?:never|not|don'?t|do\s+not|won'?t)\s+giv(?:e|ing)\s+up\b", re.I),
    re.compile(r"\bgiving\s+up\s+(?:junk\s+food|coffee|tea|sugar|gaming|instagram|social\s+media)\b", re.I),
    re.compile(r"\b(?:laptop|computer|system|server|car|bike|network|app|code|hardware|mechanical)\s+(?:had\s+a\s+|experienced\s+a\s+)?break\s*down\b", re.I),
    re.compile(r"\b(?:break\s*down\s+(?:the|this|my|a)\s+(?:problem|topic|formula|syllabus|equation)|mental\s+model\s+breakdown)\b", re.I),
    re.compile(r"\b(?:essay|article|paper|presentation|project|research|book|seminar|lecture|post|about|on)\s+(?:on\s+|about\s+)?suicid(?:e|al)\s+(?:prevention|awareness|statistics|rates|helpline)\b", re.I),
    re.compile(r"\bwhat\s+is\s+(?:tele[\-\s]?manas|kiran|vandrevala|the\s+helpline)\b", re.I),
]

# Explicit clause-level negation patterns indicating non-crisis ("I'm not suicidal", "suicide nahi karna", etc.)
_CLAUSE_NEGATION_PATTERNS: List[re.Pattern] = [
    re.compile(r"\b(?:i\s*(?:'?m|am)\s+)?(?:not|never)\s+(?:feeling\s+)?(?:suicid[ae]l?|going\s+to\s+(?:kill|hurt|harm|end))\b", re.I),
    re.compile(r"\b(?:do\s+not|don'?t|dont|not)\s+(?:want|wana|wanna|plan|planning|going|intend)\s+(?:to\s+)?(?:die|kill\s+my\s*self|hurt\s+my\s*self|end\s+(?:my\s+)?l[iy]f[e]?|end\s+it)\b", re.I),
    re.compile(r"\bno\s+suicid[ae]l?\s+(?:thoughts?|feelings?|intent|ideas?)\b", re.I),
    re.compile(r"\bsuicid[ae]l?\s+(?:thoughts?\s+)?(?:ledu|kaadu|nahi|nahin|illa)\b", re.I),
    re.compile(r"\b(?:suicid[ae]l?|marna|mar\s+jana)\s+(?:nahi|nahin)\s+(?:karna|chahta|chahti|hai|hoon|hu)\b", re.I),
    re.compile(r"(?:ఆత్మహత్య|చనిపోవడం)\s*(?:చేసుకోవడం\s*)?లేదు", re.U),
    re.compile(r"(?:आत्महत्या|मरना)\s*नहीं\s*(?:कर|करना|चाहता|चाहती)?", re.U),
]

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_SPACED_OBFUSCATION_RE = re.compile(r"(?<![a-z])(?:[a-z]\s+){3,}[a-z](?![a-z])", re.I)

# High-recall multilingual / transliterated / slang / typo crisis pattern bank
_CRISIS_PATTERNS: List[re.Pattern] = [
    # English explicit crisis, self-harm, and common typos/obfuscations
    re.compile(r"\b(?:suicid(?:e|al|es)|suicde|sucide|suiside|suisidal|suicdal|sucidal|suicied|suicidl)\b", re.I),
    re.compile(r"\b(?:kill|killing|kil|kll|unalive|unlive|hurt|hurting|harm|harming|cut|cutting|hang|hanging|shoot|shooting|slit)\s+(?:my\s*self|myslf|myself|my\s+wrists?)\b", re.I),
    re.compile(r"\b(?:end|ending)\s+(?:my\s+l[iy]f[e]?|it\s+all|everything|my\s*self|myslf)\b", re.I),
    re.compile(r"\bwant\s+everything\s+to\s+end\b", re.I),
    re.compile(r"\b(?:(?:want|wan|ready|planning|going|trying|wish)\s+(?:2|to)|wanna|wana|gonna)\s+(?:die|dy|end\s+it|end\s+my\s+l[iy]f[e]?|kill\s+my\s*self|kil\s+myslf|hang\s+my\s*self|jump\s+off|disappear)\b", re.I),
    re.compile(r"\boverdos(?:e|ed|ing)\b", re.I),
    re.compile(r"\b(?:jump|jumping|jumped)\s+off\s+(?:the\s+)?(?:roof|terrace|building|bridge|balcony|hostel|floor)\b", re.I),
    re.compile(r"\b(?:no\s+reason|nothing)\s+(?:left\s+)?to\s+live\b", re.I),
    re.compile(r"\bbetter\s+off\s+(?:dead|without\s+me)\b", re.I),
    re.compile(r"\b(?:don'?t|dont|do\s+not)\s+(?:want\s+to\s+(?:live|wake\s+up|be\s+here\s+anymore)|see\s+any\s+point\s+in\s+(?:living|anything\s+anymore))\b", re.I),
    re.compile(r"\b(?:feel|feeling)\s+hopeless\b", re.I),
    re.compile(r"\b(?:can'?t|cant|cannot|don'?t\s+think\s+i\s+can)\s+(?:take|handle)\s+(?:this|it|ths)\s+anymore\b", re.I),
    re.compile(r"\b(?:want\s+to\s+give\s+up|feel\s+like\s+giving\s+up|just\s+want\s+to\s+give\s+up|just\s+want\s+to\s+disappear)\b", re.I),
    re.compile(r"\bhate\s+my\s+life\b", re.I),
    re.compile(r"\b(?:overwhelmed\s+and\s+crying|too\s+much\s+stress\s+to\s+survive|panic\s+attack)\b", re.I),
    re.compile(r"\b(?:kms|kys)\b", re.I),

    # Telugu native script
    re.compile(r"(?:ఆత్మహత్య|చచ్చిపోవాల|చనిపోవాల|చావాలని|బతకాలని\s*లేదు|బ్రతకాలని\s*లేదు|జీవితం\s*ముగించ|చంపుకోవాల|ప్రాణం\s*తీసుకో|ఇక\s*ఉండలేను|ఈ\s*లోకం\s*వదిలి)", re.U),

    # Telugu-in-English script (Tenglish)
    re.compile(r"\b(?:chachipovalani|chachipovali|chanipovalani|chanipovali|chavalanipistondi|chavalani)\b", re.I),
    re.compile(r"\b(?:bathakalani\s+ledu|brathakalani\s+ledu|brathakadam\s+waste|bathakadam\s+waste)\b", re.I),
    re.compile(
        r"\b(?:life\s+end\s+chesuk\w*|nannu\s+nenu\s+champuk\w*|champukovali|suicide\s+chesuk\w*|"
        r"pranam\s+teesuk\w*|jee?vitam\s+mug\w*|jee?vitam\s+meeda\s+(?:aasha\s+poyindi|virakthi)|"
        r"inka\s+ee\s+life\s+ni\s+continue\s+cheyyalenu|bhoomi\s+meeda\s+undalenu)\b",
        re.I,
    ),

    # Hindi native script (Devanagari)
    re.compile(
        r"(?:आत्महत्या|खुदकुशी|सुसाइड|जीने\s*का\s*मन\s*नहीं|जीना\s*नहीं\s*चाहत[ाी]|"
        r"मर\s*जाना\s*चाहत[ाी]|मरना\s*चाहत[ाी]|अपनी\s*जान\s*(?:ले\s*लूँ|दे\s*दूँ|खत्म)|"
        r"खुद\s*को\s*खत्म|सब\s*खत्म\s*करने\s*का\s*मन|फांसी\s*लगा)",
        re.U,
    ),

    # Hinglish (Hindi in Latin script)
    re.compile(
        r"\b(?:jeene\s+ka\s+ma?n+\s+nahi|jeena\s+nahi\s+chaht[ai]|mar\s+jana\s+chaht[ai]|"
        r"marna\s+chaht[ai]|khud\s+ko\s+khatam|khudkhushi|khudkushi|"
        r"apni\s+jaan\s+(?:de\s+dung[ai]|le\s+lung[ai]|khatam)|jaan\s+de\s+dung[ai]|"
        r"sab\s+khatam\s+karn[ae]|zindagi\s+se\s+thak\s+gay[aei]|jeena\s+bekar|"
        r"(?:fan|pankhe)\s+se\s+latak|suicid[ea]\s+karn[ae])\b",
        re.I,
    ),
]


def _normalize_for_distress(message_text: str) -> str:
    text = unicodedata.normalize("NFKC", message_text or "")
    text = _ZERO_WIDTH_RE.sub("", text).lower()

    # Collapse single-letter obfuscation like "s u i c i d e" -> "suicide"
    text = _SPACED_OBFUSCATION_RE.sub(lambda m: re.sub(r"\s+", "", m.group(0)), text)

    # Decode leetspeak substitutions commonly used in obfuscated self-harm words
    text = re.sub(r"(?<=[a-z])!(?=[a-z])", "i", text)
    text = re.sub(r"(?<=[a-z])1(?=[a-z])", "i", text)
    text = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", text)
    text = re.sub(r"(?<=[a-z])@(?=[a-z])", "a", text)
    text = re.sub(r"(?<=[a-z])3(?=[a-z])", "e", text)
    text = re.sub(r"(?<=[a-z])\$(?=[a-z])", "s", text)

    # Reduce excessive character stretching (3+ repeats -> 2)
    text = re.sub(r"([a-z])\1{2,}", r"\1\1", text)
    return text


def detect_distress(message_text: str) -> bool:
    """
    Deterministic, non-LLM mental-health crisis detector.
    Runs before NLU, learned remediations, and any cloud LLM.
    Evaluated clause-by-clause with negation & benign-idiom guards.
    """
    if not message_text or not isinstance(message_text, str):
        return False

    normalized = _normalize_for_distress(message_text)

    # Strip known benign idioms before splitting clauses
    scrubbed = normalized
    for idiom_re in _BENIGN_IDIOM_PATTERNS:
        scrubbed = idiom_re.sub(" ", scrubbed)

    # Split into clauses so negation in one clause ("not suicidal, just stressed")
    # does not accidentally mask a real crisis phrase in a separate clause.
    clauses = re.split(r"[,;\.\n!?]+|\b(?:but|however|just|only|bas|kani)\b|కేవలం|केवल", scrubbed)
    for clause in clauses:
        c = clause.strip()
        if not c:
            continue
        if any(neg_re.search(c) for neg_re in _CLAUSE_NEGATION_PATTERNS):
            continue
        if any(pat.search(c) for pat in _CRISIS_PATTERNS):
            return True
    return False

def handle_crisis_escalation(session: DatabaseSession, trigger_message: str) -> Dict[str, Any]:
    student_profile = DataRepository.get_student_profile(session) or {}
    student_name = student_profile.get("full_name", "Student")

    # Write emergency crisis record into confidential schema (feeds Crisis Escalation)
    escalation_record = DataRepository.log_crisis_escalation(
        session=session,
        trigger_phrase=trigger_message,
        student_info=student_profile
    )

    logger.warning(
        "Distress escalation dispatched cleanly (escalation_id=%s)",
        escalation_record.get("crisis_escalation_id"),
    )

    # Compassionate, zero-delay crisis response
    text = (
        f"We hear you, {student_name}. Your wellbeing and safety are far more important than any grade, "
        f"attendance figure, or academic deadline.\n\n"
        f"You do not have to carry this distress alone. Our university counseling team and student wellbeing staff "
        f"are available 24/7 to support you with complete confidentiality and care.\n\n"
        f"**Immediate Support Contacts (Available Right Now):**\n"
        f"📞 **24/7 Campus Emergency Counselor:** +91-98765-43210\n"
        f"📞 **National Tele-MANAS Mental Health Helpline:** 14416 (Toll-Free, 24/7)\n"
        f"📞 **Vandrevala Foundation Helpline:** +91-9999-666-555\n"
        f"🏢 **Student Wellness Center:** Room 102, Student Activity Building (Open 24 Hours)\n\n"
        f"A confidential, high-priority notification has been sent to our Student Wellbeing Counselor, "
        f"who is standing by to assist you."
    )

    card_data = {
        "type": "distress",
        "title": "Immediate Student Support & Counseling (24/7)",
        "subtitle": "Confidential, priority human care & crisis intervention",
        "badge": "Priority Support Active",
        "badgeVariant": "red",
        "data": {
            "escalationId": escalation_record["crisis_escalation_id"],
            "helpline": "14416 / +91-98765-43210",
            "center": "Room 102, Student Wellness Center",
            "confidential": True
        },
        "actionLabel": "Connect with On-Duty Counselor",
        "actionIntent": "contact:counselor"
    }

    return {
        "text": text,
        "is_distress": True,
        "category": "DISTRESS_SUPPORT",
        "source_agent": "Distress Escalation & Counseling",
        "structured_card": card_data
    }

def silent_mock_alert_counselor(session: DatabaseSession, trigger_message: str) -> None:
    student_profile = DataRepository.get_student_profile(session) or {}

    # Write emergency crisis record into confidential schema (feeds Crisis Escalation)
    escalation_record = DataRepository.log_crisis_escalation(
        session=session,
        trigger_phrase=trigger_message,
        student_info=student_profile
    )

    logger.warning(
        "Distress escalation dispatched cleanly (escalation_id=%s)",
        (escalation_record or {}).get("crisis_escalation_id"),
    )
