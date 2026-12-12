"""Deterministic scoring using typed values and immutable submission snapshots."""

from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db.models import Sum


ZERO = Decimal("0")
HUNDRED = Decimal("100")
PRECISION = Decimal("0.01")


def is_blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def value_text(value):
    """Lossless, human-readable snapshot representation, always UTC for times."""
    if is_blank(value):
        return ""
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValidationError("Measurement times must include a timezone.")
        return value.astimezone(datetime_timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def _utc_minute(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValidationError("Measurement times must be timezone-aware date/time values.")
    return value.astimezone(datetime_timezone.utc).replace(second=0, microsecond=0)


def _numeric(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValidationError("Numeric measurements must contain a valid number.")
    if not number.is_finite():
        raise ValidationError("Numeric measurements must be finite.")
    return number


def score_field(field, expected, submitted, penalty=Decimal("2"), task=None):
    """Score one selected field; unselected fields must never call this function.

    Blank references have no positive marks. An entered answer incurs the positive
    configured penalty magnitude as negative awarded marks. Missing expected
    answers score zero without another penalty.
    """
    marks = _numeric(field.default_marks)
    tolerance = _numeric(field.tolerance)
    penalty = _numeric(penalty)
    if min(marks, tolerance, penalty) < ZERO:
        raise ValidationError("Marks, tolerance and penalty magnitude cannot be negative.")
    mode = "numeric" if field.data_type in ("decimal", "integer") else "exact"
    if field.data_type == "datetime":
        mode = "recent" if task and task.time_mode == "recent" else "fixed_minute"
    result = {
        "field_key": field.key,
        "field_name": field.name,
        "data_type": field.data_type,
        "unit": field.unit,
        "expected_text": value_text(expected),
        "submitted_text": value_text(submitted),
        "tolerance": tolerance,
        "available_marks": ZERO if is_blank(expected) else marks,
        "awarded_marks": ZERO,
        "penalty": ZERO,
        "status": "missing",
        "scoring_mode": mode,
    }
    if is_blank(expected):
        result["status"] = "blank" if is_blank(submitted) else "irrelevant"
        if not is_blank(submitted):
            result.update(awarded_marks=-penalty, penalty=penalty)
        return result
    if is_blank(submitted):
        return result

    if field.data_type in ("decimal", "integer"):
        expected_number, submitted_number = _numeric(expected), _numeric(submitted)
        if field.data_type == "integer" and (
            expected_number != expected_number.to_integral_value()
            or submitted_number != submitted_number.to_integral_value()
        ):
            correct = False
        else:
            correct = abs(submitted_number - expected_number) <= tolerance
    elif field.data_type == "datetime":
        entered = _utc_minute(submitted)
        if mode == "recent":
            if task.reference_time is None:
                raise ValidationError("Recent-time tasks require a reference date/time.")
            reference = _utc_minute(task.reference_time)
            duration = task.lookback_minutes or 0
            if duration < 0:
                raise ValidationError("Look-back duration cannot be negative.")
            correct = reference - timedelta(minutes=duration) <= entered <= reference
        else:
            correct = entered == _utc_minute(expected)
    else:
        # Choice identifiers and text answers use exact matching after whitespace
        # trimming. Case is retained: instructors control the reference vocabulary.
        correct = str(submitted).strip() == str(expected).strip()
    result["status"] = "correct" if correct else "incorrect"
    if correct:
        result["awarded_marks"] = marks
    return result


def calculate_log(log):
    """Recompute only from persisted snapshots; never read live scoring defaults."""
    fields = log.results.aggregate(available=Sum("available_marks"), awarded=Sum("awarded_marks"))
    evidence_available = log.evidence.aggregate(value=Sum("marks_available"))["value"] or ZERO
    evidence_awarded = log.evidence.filter(status="approved").aggregate(value=Sum("marks_available"))["value"] or ZERO
    log.automatic_score = fields["awarded"] or ZERO
    log.total_available = (fields["available"] or ZERO) + evidence_available
    log.total_awarded = min(log.total_available, max(ZERO, log.automatic_score + evidence_awarded))
    log.percentage = (
        (log.total_awarded / log.total_available * HUNDRED).quantize(PRECISION, rounding=ROUND_HALF_UP)
        if log.total_available else ZERO
    )
    log.save(update_fields=["automatic_score", "total_available", "total_awarded", "percentage"])
    return log


def group_result(group, trainee):
    """Return an equal-per-task mean, pending until every member is submitted.

    The latest submission's snapshotted pass threshold governs this group. This
    freezes the threshold at its completion instead of consulting mutable global
    settings. Group membership itself remains operational configuration.
    """
    from training.models import Log, Task

    tasks = Task.objects.filter(assessment_group=group)
    task_ids = list(tasks.values_list("pk", flat=True))
    logs = list(Log.objects.filter(task_id__in=task_ids, trainee=trainee, state="submitted").order_by("submitted_at", "pk"))
    complete = bool(task_ids) and len(logs) == len(task_ids)
    pending = any(log.pending_review for log in logs)
    released = complete and all(log.feedback_released for log in logs)
    available = complete and not pending
    percentage = (
        (sum((log.percentage for log in logs), ZERO) / Decimal(len(logs))).quantize(PRECISION, rounding=ROUND_HALF_UP)
        if available else None
    )
    threshold = logs[-1].pass_percentage if logs else None
    return {
        "percentage": percentage,
        "complete": complete,
        "pending_review": pending,
        "passed": percentage >= threshold if percentage is not None else None,
        "available": available,
        "released": released,
        "pass_percentage": threshold,
        "task_count": len(task_ids),
        "submitted_count": len(logs),
    }
