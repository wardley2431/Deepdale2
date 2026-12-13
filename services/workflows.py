"""Locked submission, marking and explicit exam-release workflows."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from audit.services import record
from catalogue.models import ScoringSettings
from training.models import AssessmentGroup, Evidence, FieldResult, Log, Task

from .scoring import calculate_log, score_field


def _active(actor):
    # Account locks precede domain locks. Audit actor foreign keys also acquire
    # account locks, so taking this first prevents an inversion during deletion.
    if not actor or not actor.is_authenticated or not actor.pk:
        raise PermissionDenied("An active account is required.")
    try:
        current = get_user_model().objects.select_for_update(of=("self",)).get(pk=actor.pk)
    except get_user_model().DoesNotExist:
        raise PermissionDenied("An active account is required.")
    if not current.is_active:
        raise PermissionDenied("An active account is required.")
    return current


def _instructor(actor):
    actor = _active(actor)
    if not actor.is_instructor:
        raise PermissionDenied("Instructor access is required.")
    return actor


@transaction.atomic
def submit_log(log, actor):
    actor = _active(actor)
    task_id = Log.objects.values_list("task_id", flat=True).get(pk=log.pk)
    task = Task.objects.select_for_update(of=("self",)).select_related("course", "signal_file").get(pk=task_id)
    current = Log.objects.select_for_update(of=("self",)).select_related("trainee").get(pk=log.pk)
    if not actor.is_trainee or current.trainee_id != actor.pk:
        raise PermissionDenied("Only the trainee who owns this draft can submit it.")
    if current.state != "draft":
        raise ValidationError("This submission is already locked.")
    if actor.current_course_id != task.course_id or not task.active or not task.course.active:
        raise PermissionDenied("This task is not available in your current active course.")
    ScoringSettings.load()
    settings = ScoringSettings.objects.select_for_update().get(pk=1)
    field_links = list(task.selected_fields.select_related("field").order_by("field__order", "field__pk"))
    requirements = list(task.evidence_requirements.order_by("position"))
    if not field_links and not requirements:
        raise ValidationError("The task must assess at least one measurement field or screenshot before submission.")
    if task.time_mode == "recent" and task.reference_time is None:
        raise ValidationError("The task is missing its recent-time reference.")
    expectations = {value.field_id: value.value for value in task.signal_file.values.select_related("field")}
    answers = {value.field_id: value.value for value in current.values.select_related("field")}
    current.results.all().delete()
    for link in field_links:
        FieldResult.objects.create(
            log=current,
            field=link.field,
            **score_field(
                link.field, None if link.expect_blank else expectations.get(link.field_id),
                answers.get(link.field_id), settings.irrelevant_penalty, task,
            ),
        )
    if len(requirements) > 2 or any(item.position not in (1, 2) for item in requirements):
        raise ValidationError("A task can require at most two screenshot positions.")
    # Removed requirements must not keep contributing marks from an old draft.
    current.evidence.exclude(position__in=[item.position for item in requirements]).delete()
    for requirement in requirements:
        item, _ = Evidence.objects.get_or_create(log=current, position=requirement.position)
        item.label = requirement.label
        item.status = "pending"
        item.marks_available = settings.screenshot_marks
        item.reviewer = None
        item.reviewed_at = None
        item.comment = ""
        item.save()
    current.state = "submitted"
    current.submitted_at = timezone.now()
    current.course_id = task.course_id
    current.irrelevant_penalty = settings.irrelevant_penalty
    current.screenshot_marks = settings.screenshot_marks
    current.pass_percentage = settings.pass_percentage
    current.exam_mode_snapshot = task.exam_mode
    current.time_mode_snapshot = task.time_mode
    current.reference_time_snapshot = task.reference_time
    current.lookback_minutes_snapshot = task.lookback_minutes
    # Each submitted result needs a deliberate release, including late submissions
    # to a task whose earlier results were already released.
    current.released_at = None
    current.instructor_comment = ""
    current.save()
    calculate_log(current)
    record(actor, "log.submitted", current, before={"state": "draft"}, after={"state": "submitted", "exam_mode": current.exam_mode_snapshot}, context={"task": str(task), "course": str(task.course)})
    return current


@transaction.atomic
def reopen_log(log, actor):
    actor = _instructor(actor)
    current = Log.objects.select_for_update().get(pk=log.pk)
    if current.state != "submitted":
        raise ValidationError("Only a submitted log can be reopened.")
    if current.exam_mode_snapshot:
        raise ValidationError("Exam-mode submissions cannot be reopened.")
    current.results.all().delete()
    current.evidence.update(status="pending", marks_available=0, reviewer=None, reviewed_at=None, comment="")
    current.state = "draft"
    current.submitted_at = None
    current.released_at = None
    current.automatic_score = 0
    current.total_available = 0
    current.total_awarded = 0
    current.percentage = 0
    current.instructor_comment = ""
    current.save()
    record(actor, "log.reopened", current, before={"state": "submitted"}, after={"state": "draft"})
    return current


@transaction.atomic
def review_evidence(evidence, actor, approved, comment=""):
    actor = _instructor(actor)
    # Log locks serialize review/release of all evidence for this result.
    log = Log.objects.select_for_update().get(pk=evidence.log_id)
    current = Evidence.objects.select_for_update().get(pk=evidence.pk)
    if log.state != "submitted":
        raise ValidationError("Only submitted screenshot evidence can be reviewed.")
    if approved and not current.image:
        raise ValidationError("Missing screenshot evidence cannot be approved. Reject it instead.")
    before = {"status": current.status, "comment": current.comment}
    current.status = "approved" if approved else "rejected"
    current.comment = comment.strip()
    current.reviewer = actor
    current.reviewed_at = timezone.now()
    current.save(update_fields=["status", "comment", "reviewer", "reviewed_at"])
    calculate_log(log)
    record(actor, "evidence.reviewed", current, before=before, after={"status": current.status, "comment": current.comment}, context={"log_id": log.pk, "trainee": str(log.trainee), "task": str(log.task)})
    return current


@transaction.atomic
def set_comment(log, actor, comment):
    actor = _instructor(actor)
    current = Log.objects.select_for_update().get(pk=log.pk)
    if current.state != "submitted":
        raise ValidationError("Instructor feedback is available for submitted logs only.")
    before = current.instructor_comment
    current.instructor_comment = comment.strip()
    current.save(update_fields=["instructor_comment"])
    record(actor, "log.comment_changed", current, before={"comment": before}, after={"comment": current.instructor_comment})
    return current


def _release_logs(logs, actor, object_, action):
    if any(log.pending_review for log in logs):
        raise ValidationError("Results cannot be released because screenshot evidence still requires Instructor review.")
    when = timezone.now()
    for log in logs:
        if log.exam_mode_snapshot and not log.released_at:
            log.released_at = when
            log.save(update_fields=["released_at"])
    object_.released_at = when
    object_.save(update_fields=["released_at"])
    record(actor, action, object_, after={"released_at": when.isoformat()}, context={"submitted_logs": len(logs)})
    return object_


@transaction.atomic
def release_task(task, actor):
    actor = _instructor(actor)
    current = Task.objects.select_for_update().get(pk=task.pk)
    if current.assessment_group_id:
        raise ValidationError("Release grouped exam results through their Assessment Group.")
    logs = list(Log.objects.select_for_update().filter(task=current, state="submitted").order_by("pk"))
    if not current.exam_mode and not any(log.exam_mode_snapshot for log in logs):
        raise ValidationError("This task does not contain exam-mode results.")
    return _release_logs(logs, actor, current, "task.results_released")


@transaction.atomic
def release_group(group, actor):
    actor = _instructor(actor)
    current = AssessmentGroup.objects.select_for_update().get(pk=group.pk)
    # Lock tasks before their logs, matching submission's task lock ordering.
    tasks = list(Task.objects.select_for_update().filter(assessment_group=current).order_by("pk"))
    logs = list(Log.objects.select_for_update().filter(task__in=tasks, state="submitted").order_by("pk"))
    if not any(task.exam_mode for task in tasks) and not any(log.exam_mode_snapshot for log in logs):
        raise ValidationError("This group does not contain exam-mode results.")
    return _release_logs(logs, actor, current, "group.results_released")
