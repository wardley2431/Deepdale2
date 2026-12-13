import json
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.forms.models import model_to_dict
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.models import Rank, User
from audit.models import AuditEntry
from audit.services import record
from catalogue.models import FieldChoice, MeasurementField, ModulationField, ModulationType, ScoringSettings
from services.credentials import create_course_with_trainees
from services.deletion import delete_object
from services.evidence import validate_image
from services.scoring import group_result
from services.workflows import release_group, release_task, reopen_log, review_evidence, set_comment, submit_log
from training.forms import CourseForm, DefaultCourseForm, GroupForm, LogForm, MeasurementFieldForm, ModulationForm, RankForm, ScoringSettingsForm, SignalForm, TaskForm, TraineeFormSet, safe_id
from training.models import AssessmentGroup, Course, Evidence, EvidenceRequirement, Log, LogValue, SignalFile, SignalValue, Task, TaskField


def staff_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_instructor:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def admin_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_administrator:
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapped


def lock_actor(request, role=None):
    """Lock the actor before domain writes, matching the destructive service order."""
    try:
        actor = User.objects.select_for_update(of=('self',)).get(pk=request.user.pk)
    except User.DoesNotExist:
        raise PermissionDenied('Your account is no longer available.')
    request.user = actor
    if not actor.is_active or (role and not getattr(actor, f'is_{role}')):
        raise PermissionDenied
    return actor


def snapshot(obj):
    # Audit only committed values, excluding credential hashes and other secrets.
    data = model_to_dict(obj)
    return json.loads(json.dumps(data, default=str))


def page(request, queryset):
    return Paginator(queryset, 25).get_page(request.GET.get('page'))


def validation_text(exc):
    return ' '.join(exc.messages) if hasattr(exc, 'messages') else str(exc)


def filter_id(value):
    result = safe_id(value)
    if result is None:
        raise Http404('Invalid record identifier.')
    return result


def form_page(request, form, title, **context):
    return render(request, 'training/form.html', {'form': form, 'title': title, **context})


def pdf_response(content, filename):
    response = HttpResponse(content, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['Cache-Control'] = 'no-store, private'
    response['Pragma'] = 'no-cache'
    return response


def allowed_task(request, pk):
    queryset = Task.objects.select_related('course', 'signal_file', 'assessment_group')
    if not request.user.is_instructor:
        if not request.user.is_trainee:
            raise PermissionDenied
        queryset = queryset.filter(course_id=request.user.current_course_id, active=True, course__active=True)
    return get_object_or_404(queryset, pk=pk)


def allowed_log(request, pk):
    queryset = Log.objects.select_related('task', 'task__course', 'trainee', 'course')
    if request.user.is_administrator:
        pass
    elif request.user.is_instructor:
        queryset = queryset.filter(state='submitted')
    else:
        queryset = queryset.filter(trainee=request.user)
    return get_object_or_404(queryset, pk=pk)


@login_required
def home(request):
    return render(request, 'training/launcher.html')


@login_required
def training_home(request):
    if request.user.is_instructor:
        logs = Log.objects.filter(state='submitted')
        if request.user.current_course_id:
            logs = logs.filter(course_id=request.user.current_course_id)
        context = {'recent_logs': logs.select_related('task', 'trainee').order_by('-submitted_at')[:6], 'pending_count': logs.filter(evidence__status='pending').distinct().count()}
    else:
        context = {'tasks': Task.objects.filter(course_id=request.user.current_course_id, active=True, course__active=True).select_related('course').order_by('name')[:6] if request.user.is_trainee else []}
    return render(request, 'training/home.html', context)


@login_required
def task_list(request):
    tasks = Task.objects.select_related('course', 'signal_file', 'creator', 'assessment_group').order_by('course__name', 'name')
    if not request.user.is_instructor:
        tasks = tasks.filter(course_id=request.user.current_course_id, active=True, course__active=True) if request.user.is_trainee else tasks.none()
    elif request.GET.get('course'):
        tasks = tasks.filter(course_id=filter_id(request.GET['course']))
    if request.GET.get('q'):
        tasks = tasks.filter(Q(name__icontains=request.GET['q']) | Q(description__icontains=request.GET['q']))
    return render(request, 'training/task_list.html', {'page_obj': page(request, tasks), 'courses': Course.objects.all() if request.user.is_instructor else []})


@login_required
def task_detail(request, pk):
    task = allowed_task(request, pk)
    log = Log.objects.filter(task=task, trainee=request.user).first() if request.user.is_trainee else None
    has_capture = SignalFile.objects.filter(pk=task.signal_file_id, wsg_capture__isnull=False).exists()
    return render(request, 'training/task_detail.html', {'task': task, 'log': log, 'has_capture': has_capture})


def _task_snapshot(task):
    links = list(task.selected_fields.values_list('field_id', 'expect_blank'))
    return {
        **snapshot(task),
        'selected_fields': [key for key, _ in links],
        'extra_comments': [key for key, blank in links if blank],
        'screenshots': list(task.evidence_requirements.values('position', 'label')),
    }


@staff_required
def task_create(request, pk=None):
    signal_id = filter_id(request.GET['signal']) if request.GET.get('signal') else None
    if request.method == 'POST':
        with transaction.atomic():
            lock_actor(request, 'instructor')
            # Validate against the locked task so a concurrent submission cannot
            # slip between the assessment lock check and saving a new selection.
            task = get_object_or_404(Task.objects.select_for_update(), pk=pk) if pk else Task()
            before = _task_snapshot(task) if pk else None
            form = TaskForm(request.POST, instance=task, actor=request.user)
            if form.is_valid():
                task = form.save(commit=False)
                if not task.pk:
                    task.creator = request.user
                task.save()
                if not pk or {'selected_fields', 'signal_file'}.intersection(form.changed_data):
                    task.selected_fields.all().delete()
                    TaskField.objects.bulk_create([
                        TaskField(task=task, field=field, expect_blank=form.expects_blank(field.pk))
                        for field in form.cleaned_data['selected_fields']
                    ])
                if not pk or {'screenshot_1_label', 'screenshot_2_label'}.intersection(form.changed_data):
                    task.evidence_requirements.all().delete()
                    EvidenceRequirement.objects.bulk_create([
                        EvidenceRequirement(task=task, position=position, label=form.cleaned_data[f'screenshot_{position}_label'])
                        for position in (1, 2) if form.cleaned_data[f'screenshot_{position}_label']
                    ])
                record(request.user, 'task.updated' if pk else 'task.created', task, before=before, after=_task_snapshot(task))
                messages.success(request, 'Task saved.')
                return redirect('task_detail', pk=task.pk)
    else:
        task = get_object_or_404(Task, pk=pk) if pk else Task()
        form = TaskForm(instance=task, actor=request.user, signal_id=signal_id)
    return render(request, 'training/task_form.html', {'form': form, 'title': 'Edit Task' if pk else 'Create Task', 'task': task})


@staff_required
def signal_list(request):
    signals = SignalFile.objects.select_related('modulation', 'creator').order_by('name')
    if request.GET.get('q'):
        signals = signals.filter(name__icontains=request.GET['q'])
    return render(request, 'training/signal_list.html', {'page_obj': page(request, signals)})


@staff_required
def signal_detail(request, pk):
    signal = get_object_or_404(SignalFile.objects.select_related('modulation', 'creator'), pk=pk)
    return render(request, 'training/signal_detail.html', {'signal': signal})


@staff_required
def signal_create(request, pk=None):
    signal = get_object_or_404(SignalFile, pk=pk) if pk else SignalFile()
    before = {**snapshot(signal), 'reference_values': {value.field.key: str(value.value) if value.value is not None else None for value in signal.values.select_related('field')}} if pk else None
    modulation_id = filter_id(request.GET['modulation']) if request.GET.get('modulation') else None
    form = SignalForm(request.POST or None, instance=signal, modulation_id=modulation_id)
    if request.GET.get('modulation') and not request.POST:
        form.initial['modulation'] = request.GET['modulation']
    if request.method == 'POST' and 'calculate' in request.POST:
        filled = form.fill_calculations()
        note = ('Calculated ' + ', '.join(filled) + '.') if filled else 'No further references could be calculated from the current entries.'
        messages.info(request, note + ' Review the values before saving.')
    elif request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_actor(request, 'instructor')
            signal = form.save(commit=False)
            if not signal.pk:
                signal.creator = request.user
            signal.save()
            # Keep hidden/inactive reference values; catalogue changes must never erase answers.
            after_values = {}
            for field in form.measurement_definitions:
                value, _ = SignalValue.objects.get_or_create(signal_file=signal, field=field)
                value.set_value(form.cleaned_data[f'value_{field.pk}'])
                value.save()
                after_values[field.key] = str(value.value) if value.value is not None else None
            record(request.user, 'signal.updated' if pk else 'signal.created', signal, before=before, after={**snapshot(signal), 'reference_values': after_values})
        messages.success(request, 'Signal File saved. Blank references remain intentionally blank.')
        return redirect('signal_detail', pk=signal.pk)
    return render(request, 'training/signal_form.html', {'form': form, 'title': 'Edit Signal File' if pk else 'Create Signal File'})


@login_required
def log_list(request):
    logs = Log.objects.select_related('task', 'trainee', 'course').order_by('-created_at')
    selected_course = request.GET.get('course', str(request.user.current_course_id or '')) if request.user.is_instructor else ''
    if request.user.is_instructor:
        logs = logs.filter(state='submitted')
        if selected_course:
            logs = logs.filter(course_id=filter_id(selected_course))
        if request.GET.get('task'):
            logs = logs.filter(task_id=filter_id(request.GET['task']))
        if request.GET.get('trainee'):
            logs = logs.filter(trainee_id=filter_id(request.GET['trainee']))
        if request.GET.get('review') == 'pending':
            logs = logs.filter(evidence__status='pending').distinct()
    else:
        logs = logs.filter(trainee=request.user)
    return render(request, 'training/log_list.html', {'page_obj': page(request, logs), 'selected_course': selected_course, 'courses': Course.objects.all() if request.user.is_instructor else [], 'tasks': Task.objects.all() if request.user.is_instructor else [], 'trainees': User.objects.filter(groups__name='Trainee') if request.user.is_instructor else []})


@login_required
def log_edit(request, task_id):
    if not request.user.is_trainee:
        raise PermissionDenied
    task = allowed_task(request, task_id)
    log, created = Log.objects.get_or_create(task=task, trainee=request.user, defaults={'course': task.course})
    if log.state != 'draft':
        return redirect('log_detail', pk=log.pk)
    form = LogForm(request.POST or None, request.FILES or None, task=task, log=log)
    if request.method == 'POST' and form.is_valid():
        sanitized = {}
        for requirement in task.evidence_requirements.all():
            upload = form.cleaned_data.get(f'evidence_{requirement.position}')
            if upload:
                try:
                    sanitized[requirement.position] = validate_image(upload)
                except ValidationError as exc:
                    form.add_error(f'evidence_{requirement.position}', validation_text(exc))
        if not form.errors:
            with transaction.atomic():
                lock_actor(request, 'trainee')
                task = Task.objects.select_for_update().select_related('course').get(pk=task.pk)
                log = Log.objects.select_for_update().get(pk=log.pk)
                if log.state != 'draft' or request.user.current_course_id != task.course_id or not task.active or not task.course.active:
                    raise PermissionDenied
                if set(task.selected_fields.values_list('field_id', flat=True)) != {field.pk for field in form.measurement_definitions}:
                    form.add_error(None, 'Your Instructor changed this Task while you were editing. Reload the Draft and review the new measurement fields.')
                    return render(request, 'training/log_form.html', {'form': form, 'task': task, 'log': log, 'zones': []})
                for field in form.measurement_definitions:
                    value, _ = LogValue.objects.get_or_create(log=log, field=field)
                    value.set_value(form.cleaned_data[f'value_{field.pk}'])
                    value.save()
                requirements = task.evidence_requirements.all()
                log.evidence.exclude(position__in=requirements.values_list('position', flat=True)).delete()
                for requirement in requirements:
                    existing = log.evidence.filter(position=requirement.position).first()
                    if requirement.position in sanitized:
                        if existing and existing.image:
                            old_name, storage = existing.image.name, existing.image.storage
                            transaction.on_commit(lambda name=old_name, store=storage: store.delete(name))
                        existing = existing or Evidence(log=log, position=requirement.position)
                        existing.label = requirement.label
                        existing.image = sanitized[requirement.position]
                        existing.status = 'pending'
                        existing.save()
                    elif form.cleaned_data.get(f'remove_evidence_{requirement.position}') and existing:
                        existing.delete()
                record(request.user, 'log.draft_saved', log, after={'state': log.state, 'task': task.pk, 'field_count': len(form.measurement_definitions), 'screenshot_count': log.evidence.count()})
            messages.success(request, 'Draft saved.')
            return redirect('log_detail', pk=log.pk) if request.POST.get('save_and_continue') else redirect('log_edit', task_id=task.pk)
    zones = []
    for requirement in task.evidence_requirements.order_by('position'):
        zones.append({'requirement': requirement, 'field': form[f'evidence_{requirement.position}'], 'remove': form[f'remove_evidence_{requirement.position}'], 'evidence': log.evidence.filter(position=requirement.position).first()})
    return render(request, 'training/log_form.html', {'form': form, 'task': task, 'log': log, 'zones': zones})


@login_required
def log_detail(request, pk):
    log = allowed_log(request, pk)
    show_feedback = request.user.is_instructor or (log.state == 'submitted' and log.feedback_released)
    editable = request.user.pk == log.trainee_id and log.state == 'draft' and request.user.current_course_id == log.task.course_id and log.task.active and log.task.course.active
    recent_start = log.reference_time_snapshot - timedelta(minutes=log.lookback_minutes_snapshot or 0) if log.reference_time_snapshot else None
    return render(request, 'training/log_detail.html', {'log': log, 'show_feedback': show_feedback, 'editable': editable, 'values': log.values.filter(field_id__in=log.task.selected_fields.values('field_id')).select_related('field').order_by('field__order', 'field__name'), 'results': log.results.all() if show_feedback else [], 'evidence': log.evidence.order_by('position'), 'recent_window_start': recent_start if show_feedback else None})


def operation(request, obj, title, description, service, return_name, return_pk, **kwargs):
    if request.method == 'POST':
        try:
            service(obj, request.user, **kwargs)
        except ValidationError as exc:
            messages.error(request, validation_text(exc))
        else:
            messages.success(request, f'{title} complete.')
        return redirect(return_name, pk=return_pk)
    return render(request, 'training/confirm.html', {'title': title, 'object': obj, 'description': description, 'cancel_url': reverse(return_name, kwargs={'pk': return_pk}), 'button': title})


@login_required
def log_submit(request, pk):
    log = get_object_or_404(Log, pk=pk, trainee=request.user)
    if not request.user.is_trainee or log.task.course_id != request.user.current_course_id or not log.task.active or not log.task.course.active:
        raise PermissionDenied
    return operation(request, log, 'Submit Log', 'Your saved measurements and screenshots will become locked. Check your saved draft before confirming. Required screenshots remain provisional until Instructor review.', submit_log, 'log_detail', log.pk)


@staff_required
def log_reopen(request, pk):
    log = allowed_log(request, pk)
    return operation(request, log, 'Reopen Submission', 'The existing Log returns to Draft. Its score and screenshot reviews will be cleared. The trainee can edit and resubmit. Exam submissions cannot be reopened.', reopen_log, 'log_detail', log.pk)


@login_required
def evidence_file(request, pk):
    evidence = get_object_or_404(Evidence.objects.select_related('log', 'log__trainee'), pk=pk)
    allowed_log(request, evidence.log_id)
    if not evidence.image:
        raise Http404
    try:
        mime = 'image/jpeg' if evidence.image.name.lower().endswith(('.jpg', '.jpeg')) else 'image/png'
        response = FileResponse(evidence.image.open('rb'), content_type=mime)
    except FileNotFoundError:
        raise Http404
    response['Cache-Control'] = 'no-store, private'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@staff_required
@require_POST
def evidence_review(request, pk):
    evidence = get_object_or_404(Evidence, pk=pk)
    allowed_log(request, evidence.log_id)
    decision = request.POST.get('decision')
    if decision not in ('approved', 'rejected'):
        messages.error(request, 'Choose approve or reject.')
        return redirect('log_detail', pk=evidence.log_id)
    try:
        review_evidence(evidence, request.user, decision == 'approved', request.POST.get('comment', '')[:4000])
        messages.success(request, 'Screenshot review saved.')
    except ValidationError as exc:
        messages.error(request, validation_text(exc))
    return redirect('log_detail', pk=evidence.log_id)


@staff_required
@require_POST
def log_comment(request, pk):
    log = allowed_log(request, pk)
    try:
        set_comment(log, request.user, request.POST.get('comment', '')[:8000])
        messages.success(request, 'Instructor comment saved.')
    except ValidationError as exc:
        messages.error(request, validation_text(exc))
    return redirect('log_detail', pk=log.pk)


@staff_required
def task_release(request, pk):
    task = get_object_or_404(Task, pk=pk)
    return operation(request, task, 'Release Exam Results', 'Release feedback to trainees with submitted Logs. Every required screenshot must be reviewed. Grouped Tasks are released through their Assessment Group.', release_task, 'task_detail', task.pk)


@login_required
def group_list(request):
    groups = AssessmentGroup.objects.select_related('course').order_by('course__name', 'name')
    if not request.user.is_instructor:
        groups = groups.filter(course_id=request.user.current_course_id) if request.user.is_trainee else groups.none()
    return render(request, 'training/group_list.html', {'page_obj': page(request, groups)})


@staff_required
def group_create(request, pk=None):
    group = get_object_or_404(AssessmentGroup, pk=pk) if pk else AssessmentGroup()
    before = snapshot(group) if pk else None
    form = GroupForm(request.POST or None, instance=group, actor=request.user)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_actor(request, 'instructor')
            group = form.save(commit=False)
            if not group.pk:
                group.creator = request.user
            group.save()
            record(request.user, 'group.updated' if pk else 'group.created', group, before=before, after=snapshot(group))
        return redirect('group_detail', pk=group.pk)
    return form_page(request, form, 'Edit Assessment Group' if pk else 'Create Assessment Group')


@login_required
def group_detail(request, pk):
    queryset = AssessmentGroup.objects.select_related('course')
    if not request.user.is_instructor:
        queryset = queryset.filter(course_id=request.user.current_course_id)
    group = get_object_or_404(queryset, pk=pk)
    tasks = Task.objects.filter(assessment_group=group).order_by('name')
    if not request.user.is_instructor:
        tasks = tasks.filter(active=True)
    results = []
    own_result = None
    if request.user.is_instructor:
        trainee_ids = Log.objects.filter(task__assessment_group=group).values_list('trainee_id', flat=True).distinct()
        trainees = User.objects.filter(Q(current_course=group.course, groups__name='Trainee') | Q(pk__in=trainee_ids)).distinct().order_by('last_name', 'first_name')
        results = [{'trainee': trainee, 'result': group_result(group, trainee)} for trainee in trainees]
    elif request.user.is_trainee:
        result = group_result(group, request.user)
        hidden_exam_feedback = Log.objects.filter(task__assessment_group=group, trainee=request.user, state='submitted', exam_mode_snapshot=True, released_at__isnull=True).exists()
        if result['released'] or not hidden_exam_feedback:
            own_result = result
    return render(request, 'training/group_detail.html', {'group': group, 'tasks': tasks, 'results': results, 'own_result': own_result})


@staff_required
def group_release(request, pk):
    group = get_object_or_404(AssessmentGroup, pk=pk)
    return operation(request, group, 'Release Assessment Group', 'Release all submitted exam feedback in this group together. Required screenshots across the group must all be reviewed.', release_group, 'group_detail', group.pk)


@staff_required
def course_list(request):
    return render(request, 'training/course_list.html', {'page_obj': page(request, Course.objects.order_by('-active', 'name'))})


@staff_required
def course_detail(request, pk):
    course = get_object_or_404(Course, pk=pk)
    return render(request, 'training/course_detail.html', {'course': course, 'trainees': User.objects.filter(current_course=course, groups__name='Trainee').select_related('rank'), 'tasks': Task.objects.filter(course=course).order_by('name')})


@admin_required
def course_create(request):
    form = CourseForm(request.POST or None)
    formset = TraineeFormSet(request.POST or None, prefix='trainees')
    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        rows = [row.cleaned_data for row in formset if row.cleaned_data and not row.cleaned_data.get('DELETE')]
        try:
            course, content = create_course_with_trainees(form.cleaned_data, rows, request.user)
        except ValidationError as exc:
            form.add_error(None, validation_text(exc))
        else:
            messages.success(request, f'Course {course.name} created with {len(rows)} trainees. Print the downloaded credentials and store them securely.')
            return pdf_response(content, f'deepdale2-course-{course.pk}-credentials.pdf')
    return render(request, 'training/course_form.html', {'form': form, 'formset': formset})


@admin_required
def course_edit(request, pk):
    course = get_object_or_404(Course, pk=pk)
    before = snapshot(course)
    form = CourseForm(request.POST or None, instance=course)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_actor(request, 'administrator')
            course = form.save()
            record(request.user, 'course.updated', course, before=before, after=snapshot(course))
        return redirect('course_detail', pk=course.pk)
    return form_page(request, form, 'Edit Course')


@staff_required
def default_course(request):
    form = DefaultCourseForm(request.POST or None, initial={'course': request.user.current_course_id})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_actor(request, 'instructor')
            before = {'course': request.user.current_course_id}
            request.user.current_course = form.cleaned_data['course']
            request.user.save(update_fields=['current_course'])
            record(request.user, 'instructor.default_course_changed', request.user, before=before, after={'course': request.user.current_course_id})
        messages.success(request, 'Default Course updated.')
        return redirect('home')
    return form_page(request, form, 'Change default Course', description='This alignment preselects Course filters and Task forms. You can still access every Course.')


SETTINGS_FORMS = {'rank': (Rank, RankForm), 'modulation': (ModulationType, ModulationForm), 'field': (MeasurementField, MeasurementFieldForm), 'scoring': (ScoringSettings, ScoringSettingsForm)}


@admin_required
def settings_view(request):
    return render(request, 'training/settings.html', {'ranks': Rank.objects.all(), 'modulations': ModulationType.objects.all(), 'fields': MeasurementField.objects.order_by('order', 'name'), 'scoring': ScoringSettings.load()})


@admin_required
def comment_matrix(request):
    modes = list(ModulationType.objects.filter(active=True))
    assignments = set(ModulationField.objects.values_list('field_id', 'modulation_id'))
    rows = [
        (field, [field.common or (field.pk, mode.pk) in assignments for mode in modes])
        for field in MeasurementField.objects.filter(active=True).order_by('-common', 'order', 'name')
    ]
    return render(request, 'training/comment_matrix.html', {'modes': modes, 'rows': rows})


@admin_required
def setting_edit(request, kind, pk=None):
    if kind not in SETTINGS_FORMS:
        raise Http404
    model, form_class = SETTINGS_FORMS[kind]
    obj = ScoringSettings.load() if kind == 'scoring' else get_object_or_404(model, pk=pk) if pk else model()
    before = snapshot(obj) if obj.pk else None
    if kind == 'field' and obj.pk:
        before['applicable_modulations'] = list(obj.modulations.values_list('pk', flat=True))
        before['choices'] = list(FieldChoice.objects.filter(field=obj).values('value', 'label', 'order'))
    if kind == 'modulation' and obj.pk:
        before['applicable_fields'] = list(ModulationField.objects.filter(modulation=obj).values_list('field_id', flat=True))
    form = form_class(request.POST or None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            lock_actor(request, 'administrator')
            obj = form.save()
            after = snapshot(obj)
            if kind == 'modulation':
                ModulationField.objects.filter(modulation=obj).delete()
                ModulationField.objects.bulk_create([ModulationField(modulation=obj, field=field) for field in form.cleaned_data['applicable_fields']])
                after['applicable_fields'] = list(form.cleaned_data['applicable_fields'].values_list('pk', flat=True))
            if kind == 'field':
                FieldChoice.objects.filter(field=obj).delete()
                FieldChoice.objects.bulk_create([FieldChoice(field=obj, value=value, label=label, order=index) for index, (value, label) in enumerate(form.parsed_choices)])
                after['choices'] = form.parsed_choices
                if 'applicable_modulations' in form.changed_data or not before:
                    obj.modulations.set(form.cleaned_data['applicable_modulations'])
                after['applicable_modulations'] = list(obj.modulations.values_list('pk', flat=True))
            record(request.user, f'settings.{kind}.updated' if before else f'settings.{kind}.created', obj, before=before, after=after, settings_change=True)
        messages.success(request, 'Option saved. Submitted scoring snapshots are preserved.')
        return redirect('settings')
    label = 'comment' if kind == 'field' else f'{kind.title()} option'
    return form_page(request, form, f'{"Edit" if obj.pk else "Create"} {label}')


@admin_required
def audit_list(request):
    entries = AuditEntry.objects.order_by('-created_at')
    if request.GET.get('settings') == '1':
        entries = entries.filter(settings_change=True)
    if request.GET.get('q'):
        entries = entries.filter(Q(actor_name__icontains=request.GET['q']) | Q(action__icontains=request.GET['q']) | Q(object_label__icontains=request.GET['q']))
    if request.GET.get('action'):
        entries = entries.filter(action=request.GET['action'])
    if request.GET.get('actor'):
        entries = entries.filter(actor_id=filter_id(request.GET['actor']))
    return render(request, 'training/audit_list.html', {'page_obj': page(request, entries), 'actions': AuditEntry.objects.order_by('action').values_list('action', flat=True).distinct(), 'actors': User.objects.order_by('username')})


DELETE_MODELS = {'course': Course, 'user': User, 'task': Task, 'signal': SignalFile, 'log': Log, 'group': AssessmentGroup, 'rank': Rank, 'modulation': ModulationType, 'field': MeasurementField}


@staff_required
def delete_view(request, kind, pk):
    if kind not in DELETE_MODELS:
        raise Http404
    if kind in ('course', 'user', 'rank', 'modulation', 'field') and not request.user.is_administrator:
        raise PermissionDenied
    obj = get_object_or_404(DELETE_MODELS[kind], pk=pk)
    if kind == 'log':
        allowed_log(request, obj.pk)
    impacts = []
    blocked = False
    if kind == 'course':
        impacts = [f'{User.objects.filter(current_course=obj, groups__name="Trainee").count()} trainee accounts', f'{Task.objects.filter(course=obj).count()} Tasks and their Logs', 'Screenshot files associated with deleted Logs', 'Instructor alignment will be cleared; Instructor accounts remain']
    elif kind == 'user':
        impacts = [f'{Log.objects.filter(trainee=obj).count()} trainee Logs', f'{Task.objects.filter(creator=obj).count()} owned Tasks and their Logs', 'All associated screenshot files']
    elif kind in ('task', 'signal', 'group'):
        tasks = Task.objects.filter(pk=obj.pk) if kind == 'task' else Task.objects.filter(signal_file=obj) if kind == 'signal' else Task.objects.filter(assessment_group=obj)
        if kind == 'group':
            impacts = ['Tasks will be removed from this group and remain available.']
        else:
            impacts = [f'{tasks.count()} Tasks', f'{Log.objects.filter(task__in=tasks).count()} Logs and their screenshot files']
        if kind == 'signal' and tasks.exists() and not request.user.is_administrator:
            blocked = True
            impacts = ['Tasks currently use this Signal File. An Administrator must confirm removal of all dependent Tasks, Logs and screenshots.']
    elif kind == 'log':
        impacts = ['This Log, its scoring snapshot and all screenshot files']
    else:
        impacts = ['Catalogue values in use may block this deletion. Deactivate an option to preserve existing references.']
    destinations = {'course': 'course_list', 'user': 'user_list', 'task': 'task_list', 'signal': 'signal_list', 'log': 'log_list', 'group': 'group_list', 'rank': 'settings', 'modulation': 'settings', 'field': 'settings'}
    if request.method == 'POST' and not blocked:
        try:
            delete_object(obj, request.user)
        except ValidationError as exc:
            messages.error(request, validation_text(exc))
        else:
            messages.success(request, 'Object and the specified dependent records deleted.')
            return redirect(destinations[kind])
    return render(request, 'training/confirm.html', {'title': 'Delete ' + kind.title(), 'object': obj, 'description': 'Are you sure? This permanently removes the records listed below. Audit entries remain.', 'impacts': impacts, 'danger': True, 'blocked': blocked, 'button': 'Delete permanently', 'cancel_url': reverse(destinations[kind])})
