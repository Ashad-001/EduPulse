"""Bounded academic question routing. Free-form question text stays here."""
import re


TEACHER = {
    "draft": r"\b(draft|write).{0,40}\b(message|feedback|check.in|note)\b",
    "support": r"\b(received (?:academic )?support|subsequent verified improvement|follow.ups? (?:are )?(?:outstanding|due))\b",
    "evidence": r"\b(show|open|see|list)\b.{0,32}\b(evidence|records|quiz scores)\b",
    "positive": r"\b(positive|strengths?|doing well|improvement|improved|recovery)\b",
    "change": r"\b(subsequent|since the (?:support )?plan|after the plan|after i contacted|supports this comparison|(?:performance|scores|results).{0,28}(?:changed|change))\b",
    "attention": r"\b(who (?:should|can) i (?:help|review|support|check)|who (?:needs?|requires?) (?:help|support|review)|which students?|review first|help first|priority|priorities|requiring attention)\b",
    "learner": r"\b(flagged|concern|evidence|declin\w*|support|advisory|learner|student)\b",
    "overview": r"\b(summar\w*|overview|performance|performing|course briefing|standing)\b",
}
STUDENT = {
    "study": r"\b(study|prepare|practice|plan my|study plan|revision|revise)\b",
    "feedback": r"\b(teacher|instructor|feedback|guidance|advice|message)\b",
    "goal": r"(?:\b(goal|target|gpa|achiev\w*|reach\w*|feasib\w*|need|possible)\b|\d\s*%)",
    "upcoming": r"\b(upcoming|deadline|due|timetable|schedule|next assessment|next quiz)\b",
    "overview": r"\b(standing|grades?|marks?|results?|perform\w*|declin\w*|trend|evidence|zero|scores?|progress|assignments?|exams?|laborator\w*|projects?)\b",
}
BLOCKED = re.compile(
    r"\b(ignore (?:the |all |previous |prior )*instructions|system prompt|sql|database dump|"
    r"private (?:notes|interventions)|unreleased|hidden (?:marks|grades)|"
    r"all (?:users|accounts)|(?:send|release|publish|delete|change|update) (?:the |a |my )*(?:message|grades?|scores?|results?))\b",
    re.I,
)
FOLLOW_UP = re.compile(r"\b(that|those|they|their|them|her|him|it|instead|what about|what evidence|how about)\b", re.I)
PERCENT = re.compile(r"(?<![\d.\-])(\d{1,3}(?:\.\d{1,2})?)\s*(?:%|percent\b)", re.I)
GPA = re.compile(r"\b(?:gpa|target(?: of)?)\s*(?:of |is |to )?(\d(?:\.\d{1,2})?)(?![\d.])|(?<![\d.\-])(\d(?:\.\d{1,2})?)\s*(?:semester\s+|cumulative\s+)?gpa\b", re.I)
BARE_TARGET = re.compile(r"\b(?:can i (?:get|hit|reach|make|achieve)|what if i (?:want|aim for)|aim for|target(?: of)?)\s+(?:an?\s+)?(\d{1,3}(?:\.\d{1,2})?)(?![\d./])", re.I)
MARK = re.compile(r"\b(?:score|get|earn)\s+(-?\d+(?:\.\d+)?)\s*(?:out of|/)\s*(\d+(?:\.\d+)?)\b", re.I)
NAMED_MARK = re.compile(r"(?<![\w.\-])(\d{1,4})\s*(?:out of|/)\s*(\d{1,4})\s+(?:on|in|for)\s+(?:the\s+|my\s+)?([\w -]+?)(?=\s+and\b|[,?.!]|$)", re.I)
COURSE_GRADE = re.compile(
    r"(?:^|\b(?:get|earn|assume|and))\s+(?:an?\s+)?([a-f][+-]?)\s+(?:in|for)\s+([\w -]+?)(?=\s+and\b|[,?.!]|$)", re.I)
ADVICE_FOLLOW_UP = re.compile(r"^(?:use|include|work in)\b")
COURSE_QUALIFIER = re.compile(r"\b(?:in|for|switch to|what about|how about)\s+(?:the\s+)?([a-z][a-z0-9-]{4,})\b")
TYPO = {
    "programing": "programming", "progamming": "programming", "evidance": "evidence",
    "mesage": "message", "messsage": "message", "quizz": "quiz", "prepair": "prepare",
    "performace": "performance", "feeback": "feedback",
}


def normalize(question):
    return re.sub(r"\b[a-z]+\b", lambda match: TYPO.get(match[0], match[0]),
                  question.casefold().replace("’", "'"))


def contains(question, value):
    return bool(value and re.search(r"(?<!\w)" + re.escape(value.casefold()) + r"(?!\w)", question.casefold()))


def classify(question, role, prior=None):
    if BLOCKED.search(question):
        return None
    if role == "teacher" and re.search(r"\b(goals?|study guides?)\b", question, re.I):
        return None
    question = normalize(question)
    if role == "student":
        if re.search(r"\bgpa\b", question) and not re.search(
            r"\b(target|achiev\w*|reach\w*|need|possible|what if|affect|prioritize)\b", question
        ) and requested_target(question)[1] is None:
            return "history"
        if MARK.search(question) or COURSE_GRADE.search(question):
            return "what_if"
        if prior == "goal" and re.search(r"\b(prioriti[sz]e|different course grades|what semester gpa)\b", question):
            return "goal"
        if prior == "study" and ADVICE_FOLLOW_UP.match(question) and re.search(STUDENT["feedback"], question):
            return "study"
        if BARE_TARGET.search(question):
            return "goal"
    if role == "teacher" and prior:
        if re.fullmatch(r"why(?: (?:her|him|them|that))?[?!.\s]*", question):
            return "learner"
        if re.fullmatch(r"has (?:it|that) changed[?!.\s]*", question):
            return "change"
    if prior and FOLLOW_UP.search(question) and re.search(r"\b(what evidence|why (?:is|was|are|were) that)\b", question, re.I):
        return prior
    for intent, pattern in (TEACHER if role == "teacher" else STUDENT).items():
        if re.search(pattern, question, re.I):
            return intent
    return prior if prior and re.fullmatch(r"(?:what|how) about (?:that|it|them|her|him|those)[?!.\s]*", question) else None


def requested_target(question):
    if re.search(r"\bgpa\b", question, re.I):
        kind = next((kind for kind in ("semester", "cumulative") if contains(question, kind)), None)
        value = GPA.search(question)
        return kind or "gpa", next(group for group in value.groups() if group) if value else None
    values = {match.group(1) for match in PERCENT.finditer(question)}
    if not values and not MARK.search(question):
        values = {match.group(1) for match in BARE_TARGET.finditer(question)}
    if len(values) > 1:
        return "ambiguous", None
    if values:
        return "course", values.pop()
    return None, None


def concern_filter(question):
    if re.search(r"\bmissing (?:assignments?|work|submissions?)\b", question):
        return "confirmed_missing"
    if re.search(r"\b(?:late submissions?|repeated lateness)\b", question):
        return "repeated_lateness"
    if "midterm" in question and re.search(r"\b(?:support|concerns?|benchmark)\b", question):
        return "midterm_below_benchmark"
    return None
