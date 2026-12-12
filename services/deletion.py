"""Explicit role-dependent destruction; screenshots are removed after commit."""

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models.deletion import ProtectedError

from accounts.models import Rank
from audit.services import record
from catalogue.models import FieldChoice, MeasurementField, ModulationField, ModulationType, ScoringSettings
from training.models import AssessmentGroup, Course, Evidence, Log, SignalFile, Task


def _administrator(actor):
    if not actor.is_administrator:
        raise PermissionDenied("Only an Administrator can delete this item.")


def _instructor(actor):
    if not actor.is_instructor:
        raise PermissionDenied("Only an Instructor can delete this item.")


def _impact(tasks=None, logs=None, users=None):
    """Keep useful identity/count context, without preserving deleted result data."""
    context = {}
    if users is not None:
        context["users"] = list(users.values("id", "username"))
    if tasks is not None:
        context["tasks"] = list(tasks.values("id", "name"))
        task_log_ids = list(Log.objects.filter(task__in=tasks).values_list("pk", flat=True))
    else:
        task_log_ids = []
    log_ids = set(task_log_ids)
    if logs is not None:
        log_ids.update(logs.values_list("pk", flat=True))
    context["log_ids"] = sorted(log_ids)
    context["screenshot_count"] = Evidence.objects.filter(log_id__in=log_ids).exclude(image="").count()
    return context


def _protect_account(user, actor):
    if user.pk == actor.pk:
        raise ValidationError("You cannot delete your own account.")
    if user.is_administrator:
        others = get_user_model().objects.select_for_update().filter(is_active=True).exclude(pk=user.pk)
        if not any(candidate.is_administrator for candidate in others):
            raise ValidationError("The last active Administrator account cannot be deleted.")


@transaction.atomic
def delete_object(obj, actor):
    if not actor or not actor.is_authenticated or not actor.pk:
        raise PermissionDenied("An active account is required.")
    supported = (Course, get_user_model(), Task, SignalFile, Log, AssessmentGroup, Rank, ModulationType, MeasurementField, ModulationField, FieldChoice)
    if isinstance(obj, ScoringSettings):
        raise ValidationError("Global scoring defaults cannot be deleted. Edit them instead.")
    if not isinstance(obj, supported):
        raise ValidationError("This object does not support operational deletion.")
    # Destruction is rare and can span courses, owners, trainees and audit actor
    # foreign keys. Serialize account locks before any domain locks, in one stable
    # order, so it cannot invert the actor-first ordering of normal mutations.
    list(get_user_model().objects.select_for_update(of=("self",)).order_by("pk").values_list("pk", flat=True))
    try:
        actor = get_user_model().objects.get(pk=actor.pk)
    except get_user_model().DoesNotExist:
        raise PermissionDenied("An active account is required.")
    if not actor.is_active:
        raise PermissionDenied("An active account is required.")
    current = type(obj).objects.select_for_update().get(pk=obj.pk)
    context = {}
    settings_change = isinstance(current, (Rank, ModulationType, MeasurementField, ModulationField, FieldChoice))
    before = {"id": current.pk, "label": str(current)}

    if isinstance(current, Course):
        _administrator(actor)
        # Instructor alignment is SET_NULL. Inactive trainees must still be
        # destroyed, so use durable role groups rather than active-user properties.
        trainees = get_user_model().objects.filter(current_course=current, groups__name="Trainee").exclude(groups__name__in=["Instructor", "Administrator"]).exclude(is_superuser=True).distinct()
        tasks = Task.objects.filter(course=current)
        context = _impact(tasks=tasks, logs=Log.objects.filter(trainee__in=trainees), users=trainees)
        for trainee in list(trainees):
            _protect_account(trainee, actor)
            record(actor, "user.deleted", trainee, before={"username": trainee.username}, context={"cascade_from_course": before})
            trainee.delete()
    elif isinstance(current, get_user_model()):
        _administrator(actor)
        _protect_account(current, actor)
        context = _impact(tasks=Task.objects.filter(creator=current), logs=current.logs.all())
        before.update(username=current.username, groups=list(current.groups.values_list("name", flat=True)))
    elif isinstance(current, Task):
        _instructor(actor)
        context = _impact(tasks=Task.objects.filter(pk=current.pk))
    elif isinstance(current, SignalFile):
        _instructor(actor)
        tasks = Task.objects.filter(signal_file=current)
        if tasks.exists():
            if not actor.is_administrator:
                raise ValidationError("This Signal File is used by Tasks. Only an Administrator can confirm deletion of it and all dependent Tasks, Logs and screenshots.")
            context = _impact(tasks=tasks)
            for task in list(tasks):
                record(actor, "task.deleted", task, before={"id": task.pk, "name": task.name}, context={"cascade_from_signal": before})
                task.delete()
    elif isinstance(current, Log):
        _instructor(actor)
        context = _impact(logs=Log.objects.filter(pk=current.pk))
    elif isinstance(current, AssessmentGroup):
        _instructor(actor)
        context = {"tasks_ungrouped": list(current.tasks.values("id", "name"))}
    else:
        _administrator(actor)

    action = f"{current._meta.model_name}.deleted"
    record(actor, action, current, before=before, context=context, settings_change=settings_change)
    try:
        return current.delete()
    except ProtectedError:
        raise ValidationError("This configuration item is referenced by operational records. Mark it inactive or remove its references before deletion.")
