"""Pure Task41 contract validation. Context assertions are not authentication."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import hmac
import json
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CONTRACTS={"assessment_definition.v1":"definition","assessment_attempt.v1":"attempt","assessment_result.v1":"result"}
COMMON={"contract","profile_version","receipt_key","source_identifier","identity","source_revision","source_times","change","facts","content_hash"}
RELATIONS={"student_ref","assessment_ref","offering_ref","applicable_definition_revision"}
FACTS={
    "definition":{"title","category","source_category","score_kind","maximum_score","weight","deadline","availability","publication"},
    "attempt":{"attempt_sequence","submission_state","submitted_at","participation_state","due_context","late_state"},
    "result":{"result_state","score_kind","raw_score","raw_label","maximum_score","graded_at","authority_state","publication","correction_reason"},
}
SCALES=("numeric","letter","pass_fail","rubric","other","unknown")
HASH=re.compile(r"[0-9a-f]{64}\Z")
INSTANT=re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})\Z")


class ContractError(ValueError):
    def __init__(self,code):
        self.code=code
        super().__init__(code)  # Never include a payload, ID, score or raw exception.


@dataclass(frozen=True)
class ValidationContext:
    institution: str
    source_institution: str
    source_identifier: str
    principal: str
    approved_profile: str | None = None
    correction_reasons: tuple[str,...] = ()


@dataclass(frozen=True)
class Observation:
    canonical_json: str
    content_hash: str
    context: ValidationContext
    receipt_key: str
    identity_key: str | None
    issues: tuple[str,...]
    origin: str = "unknown"

    @property
    def payload(self): return json.loads(self.canonical_json)

    @property
    def receipt_identity(self):
        return (self.context.institution,self.context.source_identifier,self.context.principal,self.receipt_key)

    @property
    def scope(self):
        return (self.context.institution,self.context.source_identifier,self.payload["contract"],self.identity_key)


def fail(code): raise ContractError(code)


def obj(value,keys):
    if type(value) is not dict or set(value)!=set(keys): fail("field_set")
    return value


def text(value,limit,*,empty=False):
    if not isinstance(value,str) or len(value)>limit or (not empty and not value.strip()) or any(ord(c)<32 or ord(c)==127 for c in value): fail("invalid_text")
    try: value.encode("utf8")
    except UnicodeError: fail("invalid_text")
    return value


def choice(value,values):
    if not isinstance(value,str) or value not in values: fail("unsupported_state")
    return value


def positive_integer(value):
    if type(value) is not int or value<1: fail("invalid_sequence")
    return value


def decimal(value):
    if value is None: return None
    if isinstance(value,bool) or not isinstance(value,(str,int,Decimal)) or len(str(value))>64: fail("invalid_decimal")
    try:
        parsed=Decimal(value)
        if not parsed.is_finite() or (parsed!=0 and parsed.adjusted()>15): fail("invalid_decimal")
        with localcontext() as context:
            context.prec=34
            exact=parsed.quantize(Decimal("0.00000001"))
        if parsed!=exact or len(exact.as_tuple().digits)>24: fail("invalid_decimal")
        if exact==0: return "0"
        return format(exact,"f").rstrip("0").rstrip(".")
    except (InvalidOperation,ValueError,OverflowError): fail("invalid_decimal")


def instant(value):
    if value is None: return None
    if not isinstance(value,str) or not INSTANT.fullmatch(value): fail("invalid_instant")
    try:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        if parsed.utcoffset() is None: fail("invalid_instant")
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError,OverflowError): fail("invalid_instant")


def ref(value):
    obj(value,{"context","id"});text(value["context"],255,empty=True);text(value["id"],255)


def locator(value,issues):
    if type(value) is not dict: fail("field_set")
    kind=choice(value.get("kind"),("unresolved","source_revision","observation_hash"))
    obj(value,{"kind"} if kind=="unresolved" else {"kind","value"})
    if kind=="unresolved": issues.append("revision_unresolved")
    elif kind=="source_revision": text(value["value"],128)
    elif not isinstance(value["value"],str) or not HASH.fullmatch(value["value"]): fail("invalid_hash")


def identity(value,category,profile,issues,*,allow_unresolved=True):
    if type(value) is not dict: fail("field_set")
    kind=choice(value.get("kind"),("external","unresolved","sequence","profile_key"))
    if kind=="external": obj(value,{"kind","ref"});ref(value["ref"])
    elif kind=="unresolved":
        obj(value,{"kind"})
        if not allow_unresolved or category=="definition": fail("identity_context")
        issues.append("identity_unresolved")
    elif kind=="sequence":
        obj(value,{"kind","value"})
        if category!="attempt": fail("identity_context")
        positive_integer(value["value"]);issues.append("identity_scheme_unresolved")
    else:
        obj(value,{"kind","profile_version","context","value"})
        if category!="result" or value["profile_version"]!=profile: fail("identity_context")
        text(value["context"],255,empty=True);text(value["value"],255);issues.append("identity_scheme_unresolved")


def definition_ref(value,assessment,issues):
    obj(value,{"definition_ref","revision"});ref(value["definition_ref"])
    if value["definition_ref"]!=assessment: fail("definition_reference_mismatch")
    locator(value["revision"],issues)


def deadline(value):
    obj(value,{"precision","date","instant","timezone"})
    precision=choice(value["precision"],("unknown","date_only","instant"))
    zone=value["timezone"]
    if zone is not None:
        text(zone,64)
        try: ZoneInfo(zone)
        except (ZoneInfoNotFoundError,ValueError): fail("invalid_timezone")
    if precision=="unknown":
        if any(value[k] is not None for k in ("date","instant","timezone")): fail("deadline_context")
    elif precision=="date_only":
        if not isinstance(value["date"],str) or value["instant"] is not None: fail("deadline_context")
        try:
            if date.fromisoformat(value["date"]).isoformat()!=value["date"]: fail("invalid_date")
        except ValueError: fail("invalid_date")
    else:
        if value["date"] is not None or zone is None or value["instant"] is None: fail("deadline_context")
        value["instant"]=instant(value["instant"])


def definition_facts(facts):
    text(facts["title"],200)
    choice(facts["category"],("assignment","quiz","midterm","final_exam","project","laboratory","other","unknown"))
    if facts["source_category"] is not None: text(facts["source_category"],128)
    choice(facts["score_kind"],SCALES)
    facts["maximum_score"]=decimal(facts["maximum_score"])
    if facts["maximum_score"] is not None and (facts["score_kind"]!="numeric" or Decimal(facts["maximum_score"])<=0): fail("score_context")
    weight=facts["weight"]
    if weight is not None:
        obj(weight,{"value","unit","scope"});weight["value"]=decimal(weight["value"])
        choice(weight["unit"],("percentage","fraction","relative"));text(weight["scope"],128)
        if weight["value"] is None or Decimal(weight["value"])<0 or (weight["unit"]=="percentage" and Decimal(weight["value"])>100) or (weight["unit"]=="fraction" and Decimal(weight["value"])>1): fail("weight_context")
    deadline(facts["deadline"])
    choice(facts["availability"],("unknown","available","unavailable"));choice(facts["publication"],("unknown","unpublished","published"))


def attempt_facts(body,issues):
    facts=body["facts"];sequence=facts["attempt_sequence"]
    if sequence is not None: positive_integer(sequence)
    if body["identity"]["kind"]=="sequence" and body["identity"]["value"]!=sequence: fail("sequence_mismatch")
    choice(facts["submission_state"],("unknown","not_submitted","submitted"))
    choice(facts["participation_state"],("unknown","expected","excused","exempt"))
    facts["submitted_at"]=instant(facts["submitted_at"])
    if facts["submitted_at"] is not None and facts["submission_state"]!="submitted": fail("submission_context")
    due=facts["due_context"]
    if type(due) is not dict: fail("field_set")
    kind=choice(due.get("kind"),("unknown","definition","override"))
    obj(due,{"kind"} if kind=="unknown" else ({"kind","definition_revision"} if kind=="definition" else {"kind","definition_revision","policy_ref","revision"}))
    if kind!="unknown":
        definition_ref(due["definition_revision"],body["assessment_ref"],issues)
        if due["definition_revision"]!=body["applicable_definition_revision"]: fail("definition_reference_mismatch")
        issues.append("deadline_confirmation_required")
    if kind=="override": ref(due["policy_ref"]);locator(due["revision"],issues);issues.append("override_unsupported")
    choice(facts["late_state"],("unknown","on_time","late"))
    if facts["late_state"]!="unknown":
        if facts["submission_state"]!="submitted" or kind=="unknown": fail("late_context")


def result_facts(body,context,issues):
    facts=body["facts"]
    choice(body["result_kind"],("attempt","aggregate"))
    attempt=body["attempt_revision_ref"]
    if body["result_kind"]=="aggregate":
        if attempt is not None: fail("result_attempt_context")
    else:
        if attempt is None: fail("result_attempt_context")
        obj(attempt,{"attempt_identity","revision"})
        identity(attempt["attempt_identity"],"attempt",body["profile_version"],issues,allow_unresolved=False);locator(attempt["revision"],issues)
    choice(facts["result_state"],("unknown","not_graded","provisional","graded","excused","exempt"))
    choice(facts["score_kind"],SCALES)
    facts["raw_score"]=decimal(facts["raw_score"]);facts["maximum_score"]=decimal(facts["maximum_score"])
    scored=facts["raw_score"] is not None;labeled=facts["raw_label"] is not None
    if labeled: text(facts["raw_label"],128)
    if (scored and (facts["score_kind"]!="numeric" or labeled)) or (labeled and facts["score_kind"] not in ("letter","pass_fail","rubric","other")) or ((scored or labeled) and facts["result_state"] not in ("provisional","graded")): fail("score_context")
    if facts["maximum_score"] is not None and (facts["score_kind"]!="numeric" or Decimal(facts["maximum_score"])<=0): fail("score_context")
    if scored:
        if Decimal(facts["raw_score"])<0: issues.append("negative_score")
        elif facts["maximum_score"] is not None and Decimal(facts["raw_score"])>Decimal(facts["maximum_score"]): issues.append("above_maximum")
    facts["graded_at"]=instant(facts["graded_at"])
    if facts["graded_at"] is not None and facts["result_state"] not in ("provisional","graded"): fail("grading_context")
    choice(facts["authority_state"],("unknown","provisional","official"));choice(facts["publication"],("unknown","unpublished","published"))
    reason=facts["correction_reason"]
    if reason is not None:
        text(reason,128)
        if reason not in context.correction_reasons: issues.append("correction_reason_unverified")


def strict_json(payload):
    if isinstance(payload,(str,bytes)):
        try:
            raw=payload.encode("utf8") if isinstance(payload,str) else payload
            if len(raw)>16384: fail("payload_too_large")
            def pairs(values):
                result={}
                for key,value in values:
                    if key in result: fail("invalid_json")
                    result[key]=value
                return result
            def invalid(value): fail("invalid_json")
            return json.loads(raw.decode("utf8"),object_pairs_hook=pairs,parse_constant=invalid)
        except (ValueError,UnicodeError,RecursionError) as error:
            if isinstance(error,ContractError): raise
            fail("invalid_json")
    if type(payload) is not dict: fail("field_set")
    try: return deepcopy(payload)
    except (RecursionError,TypeError): fail("invalid_json")


def reference_key(value):
    try: return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    except (TypeError,ValueError,RecursionError): fail("invalid_json")


def normalized(payload,context):
    if not isinstance(context,ValidationContext) or context.institution!=context.source_institution: fail("institution_mismatch")
    for value in (context.institution,context.source_identifier,context.principal): text(value,255)
    body=strict_json(payload)
    if type(body) is not dict or not isinstance(body.get("contract"),str) or body["contract"] not in CONTRACTS: fail("field_set")
    category=CONTRACTS[body["contract"]]
    additions={"offering_ref"} if category=="definition" else RELATIONS | ({"result_kind","attempt_revision_ref"} if category=="result" else set())
    obj(body,COMMON|additions);issues=[]
    text(body["source_identifier"],255)
    if body["source_identifier"]!=context.source_identifier: fail("source_mismatch")
    text(body["receipt_key"],128);text(body["profile_version"],128)
    if body["profile_version"]!=context.approved_profile: issues.append("profile_unverified")
    identity(body["identity"],category,body["profile_version"],issues)
    ref(body["offering_ref"])
    if category!="definition":
        ref(body["student_ref"]);ref(body["assessment_ref"])
        definition_ref(body["applicable_definition_revision"],body["assessment_ref"],issues)
    if body["source_revision"] is not None: text(body["source_revision"],128)
    obj(body["source_times"],{"created_at","updated_at","effective_at","observed_at"})
    for key,value in body["source_times"].items(): body["source_times"][key]=instant(value)
    obj(body["facts"],FACTS[category])
    change=obj(body["change"],{"kind","supersedes_revision","retract_fields"})
    choice(change["kind"],("observation","correction","regrade","retraction"))
    if change["kind"]=="regrade" and category!="result": fail("change_context")
    if change["supersedes_revision"] is not None: locator(change["supersedes_revision"],issues)
    retract=change["retract_fields"]
    if type(retract) is not list or any(not isinstance(k,str) or k not in FACTS[category] for k in retract) or len(retract)!=len(set(retract)): fail("change_context")
    if change["kind"]=="observation" and (change["supersedes_revision"] is not None or retract): fail("change_context")
    if change["kind"]!="retraction" and retract: fail("change_context")
    if change["kind"] in ("correction","regrade","retraction") and change["supersedes_revision"] is None: issues.append("correction_predecessor_unknown")
    if category=="definition": definition_facts(body["facts"])
    elif category=="attempt": attempt_facts(body,issues)
    else: result_facts(body,context,issues)
    if not isinstance(body["content_hash"],str) or not HASH.fullmatch(body["content_hash"]): fail("invalid_hash")
    semantic={key:value for key,value in body.items() if key not in ("content_hash","receipt_key","source_identifier")}
    canonical=reference_key(semantic)
    if len(reference_key(body).encode("utf8"))>16384: fail("payload_too_large")
    digest=hashlib.sha256(canonical.encode("utf8")).hexdigest()
    identity_key=None
    if body["identity"]["kind"]!="unresolved":
        key={"identity":body["identity"]}
        if body["identity"]["kind"]=="sequence": key.update({k:body[k] for k in ("student_ref","offering_ref","assessment_ref")})
        identity_key=reference_key(key)
    return body,digest,identity_key,tuple(dict.fromkeys(issues))


def compute_hash(payload,context): return normalized(payload,context)[1]


def validate(payload,context):
    body,digest,key,issues=normalized(payload,context)
    if not hmac.compare_digest(body["content_hash"],digest): fail("hash_mismatch")
    return Observation(reference_key(body),digest,context,body["receipt_key"],key,issues)


def _category(payload,context,expected):
    observation=validate(payload,context)
    if observation.payload["contract"]!=expected: fail("wrong_contract")
    return observation


def validate_definition(payload,context): return _category(payload,context,"assessment_definition.v1")
def validate_attempt(payload,context): return _category(payload,context,"assessment_attempt.v1")
def validate_result(payload,context): return _category(payload,context,"assessment_result.v1")
