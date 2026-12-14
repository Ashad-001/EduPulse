"""Exact draft-definition metadata; no student scores or grading calculations."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.core.exceptions import ValidationError
from django.core.validators import DecimalValidator

CATEGORIES = ["assignment", "quiz", "midterm", "final_exam", "project", "laboratory", "other", "unknown"]
SCORE_KINDS = ["numeric", "letter", "pass_fail", "rubric", "other", "unknown"]
DEFAULTS = dict(title=None, category="unknown", score_kind="unknown", maximum_score=None, weight=None, weight_unit=None,
    weight_scope=None, due_precision="unknown", due_date=None, due_at=None, due_timezone=None, publication="unknown", availability="unknown")


def _text(value, limit):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValidationError("Invalid bounded assessment metadata.")
    try: value.encode("utf8")
    except UnicodeError: raise ValidationError("Invalid Unicode metadata.") from None
    return value


def _decimal(value):
    if value is None: return None
    if isinstance(value,bool) or not isinstance(value,(Decimal,int,str)) or len(str(value))>64:
        raise ValidationError("Use an exact Decimal, integer or decimal string; no float or boolean.")
    try:
        parsed=Decimal(value)
        if not parsed.is_finite(): raise InvalidOperation
        with localcontext() as context:
            context.prec=34
            exact=parsed.quantize(Decimal("0.00000001"))
        if parsed!=exact: raise InvalidOperation
        DecimalValidator(24,8)(exact)
        return exact.copy_abs() if exact==0 else exact
    except (InvalidOperation,ValueError,OverflowError): raise ValidationError("Invalid finite metadata precision.") from None


def metadata(values, *, base=None):
    if not isinstance(values,dict) or set(values)-set(DEFAULTS): raise ValidationError("Unsupported assessment metadata fields.")
    result=dict(DEFAULTS if base is None else base); result.update(values)
    _text(result["title"],200)
    for key,choices in [("category",CATEGORIES),("score_kind",SCORE_KINDS),("publication",["unknown","unpublished","published"]),("availability",["unknown","available","unavailable"]),("due_precision",["unknown","date_only","instant"])]:
        if result[key] not in choices: raise ValidationError("Select an explicit supported metadata state.")
    for key in ("maximum_score","weight"): result[key]=_decimal(result[key])
    if result["maximum_score"] is not None and (result["score_kind"]!="numeric" or result["maximum_score"]<=0):
        raise ValidationError("An established maximum must be positive and explicitly numeric.")
    weight,unit,scope=result["weight"],result["weight_unit"],result["weight_scope"]
    if weight is None:
        if unit is not None or scope is not None: raise ValidationError("Unknown weight has no invented unit or scope.")
    else:
        if unit not in ("percentage","fraction","relative") or weight<0: raise ValidationError("Weight requires an explicit unit and nonnegative value.")
        _text(scope,128)
        if (unit=="percentage" and weight>100) or (unit=="fraction" and weight>1): raise ValidationError("Weight exceeds its declared unit range.")
    precision=result["due_precision"]
    if precision=="unknown":
        if any(result[key] is not None for key in ("due_date","due_at","due_timezone")): raise ValidationError("An unknown deadline must stay unknown.")
    else:
        if result["due_timezone"] is not None:
            _text(result["due_timezone"],64)
            try: ZoneInfo(result["due_timezone"])
            except (ZoneInfoNotFoundError,ValueError): raise ValidationError("Unknown IANA timezone.") from None
        if precision=="date_only":
            value=result["due_date"]
            try:
                if isinstance(value,str):
                    value=date.fromisoformat(value)
                    if value.isoformat()!=result["due_date"]: raise ValueError
                if type(value) is not date or result["due_at"] is not None: raise ValueError
            except (TypeError,ValueError): raise ValidationError("A date-only deadline needs only an exact calendar date.") from None
            result["due_date"]=value
        else:
            value=result["due_at"]
            try:
                if isinstance(value,str): value=datetime.fromisoformat(value)
                if not isinstance(value,datetime) or value.utcoffset() is None or result["due_date"] is not None or result["due_timezone"] is None: raise ValueError
                result["due_at"]=value.astimezone(timezone.utc)
            except (TypeError,ValueError,OverflowError): raise ValidationError("An instant deadline requires an aware time and explicit IANA timezone.") from None
    return result


def snapshot(instance):
    return {key:getattr(instance,key) for key in DEFAULTS}


def content_hash(values):
    canonical={}
    for key,value in values.items():
        if isinstance(value,Decimal): value="0" if value==0 else format(value.normalize(),"f")
        elif isinstance(value,datetime): value=value.astimezone(timezone.utc).isoformat(timespec="microseconds")
        elif isinstance(value,date): value=value.isoformat()
        canonical[key]=value
    return hashlib.sha256(json.dumps(canonical,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf8")).hexdigest()
