from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from audit.services import record
from training.models import Course
from training.views import staff_required
from .forms import AnswerForm, AssignmentForm, QuestionForm, TestForm, TestQuestions
from .models import AcceptedAnswer, Assignment, Attempt, Choice, Question, Test, TestQuestion
from .services import assign_test, check_available, locked_actor, release_results, save_draft, start_attempt, submit_attempt


def page(request, objects):
    return Paginator(objects, 25).get_page(request.GET.get('page'))


def error_message(exc):
    return ' '.join(exc.messages)


def question_snapshot(question):
    return {
        'prompt': question.prompt, 'kind': question.kind, 'explanation': question.explanation,
        'default_marks': str(question.default_marks), 'expected_number': str(question.expected_number),
        'tolerance': str(question.tolerance), 'case_sensitive': question.case_sensitive, 'active': question.active,
        'choices': list(question.choices.values('position', 'text', 'correct')),
        'accepted_answers': list(question.accepted_answers.values_list('text', flat=True)),
    }


def own_assignment(request, pk):
    assignments = Assignment.objects.select_related('course', 'test')
    if not request.user.is_instructor:
        assignments = assignments.filter(course_id=request.user.current_course_id) if request.user.is_trainee else assignments.none()
    return get_object_or_404(assignments, pk=pk)


def visible_attempt(request, pk):
    attempts = Attempt.objects.select_related('assignment', 'assignment__course', 'trainee')
    if request.user.is_instructor:
        attempts = attempts.filter(state=Attempt.State.SUBMITTED)
    else:
        attempts = attempts.filter(trainee=request.user)
    return get_object_or_404(attempts, pk=pk)


@login_required
def home(request):
    assignments = Assignment.objects.select_related('course', 'test').order_by('-created_at', '-pk')
    if not request.user.is_instructor:
        assignments = assignments.filter(course_id=request.user.current_course_id, course__active=True, active=True) if request.user.is_trainee else assignments.none()
    if request.GET.get('q'):
        assignments = assignments.filter(title__icontains=request.GET['q'])
    return render(request, 'theory/home.html', {'page_obj': page(request, assignments)})


@staff_required
def question_list(request):
    questions = Question.objects.order_by('-active', 'kind', '-updated_at')
    if request.GET.get('q'):
        questions = questions.filter(prompt__icontains=request.GET['q'])
    return render(request, 'theory/question_list.html', {'page_obj': page(request, questions)})


@staff_required
def question_edit(request, pk=None):
    question = get_object_or_404(Question, pk=pk) if pk else Question()
    form = QuestionForm(request.POST or None, instance=question)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            actor = locked_actor(request.user, instructor=True)
            question = get_object_or_404(Question.objects.select_for_update(of=('self',)), pk=pk) if pk else Question()
            before = question_snapshot(question) if pk else None
            for name in QuestionForm._meta.fields:
                setattr(question, name, form.cleaned_data[name])
            if not question.pk:
                question.creator = actor
            question.save()
            question.choices.all().delete()
            question.accepted_answers.all().delete()
            Choice.objects.bulk_create([Choice(question=question, position=index, text=text, correct=correct) for index, (text, correct) in enumerate(form.parsed_choices, 1)])
            AcceptedAnswer.objects.bulk_create([AcceptedAnswer(question=question, text=text) for text in form.parsed_answers])
            record(actor, 'theory.question_updated' if pk else 'theory.question_created', question, before=before, after=question_snapshot(question))
        messages.success(request, 'Question saved. Existing Course assignments keep their frozen version.')
        return redirect('theory:question_list')
    return render(request, 'theory/question_form.html', {'form': form, 'title': 'Edit bank question' if pk else 'Create bank question', 'description': 'Configure the answer rule for the selected question type. Every question is automatically marked.'})


@staff_required
def test_list(request):
    tests = Test.objects.order_by('-active', 'title')
    if request.GET.get('q'):
        tests = tests.filter(title__icontains=request.GET['q'])
    return render(request, 'theory/test_list.html', {'page_obj': page(request, tests)})


@staff_required
def test_edit(request, pk=None):
    test = get_object_or_404(Test, pk=pk) if pk else Test()
    form = TestForm(request.POST or None, instance=test)
    formset = TestQuestions(request.POST or None, instance=test, prefix='questions')
    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            actor = locked_actor(request.user, instructor=True)
            test = get_object_or_404(Test.objects.select_for_update(of=('self',)), pk=pk) if pk else Test()
            before = {'title': test.title, 'instructions': test.instructions, 'active': test.active, 'pass_percentage': test.pass_percentage, 'questions': list(test.questions.values('question_id', 'position', 'marks'))} if pk else None
            for name in TestForm._meta.fields:
                setattr(test, name, form.cleaned_data[name])
            if not test.pk:
                test.creator = actor
            test.save()
            rows = [row.cleaned_data for row in formset.forms if row.cleaned_data and not row.cleaned_data.get('DELETE')]
            # Rebuild the ordered selection atomically, allowing positions to be swapped.
            test.questions.all().delete()
            TestQuestion.objects.bulk_create([TestQuestion(test=test, question=row['question'], position=row['position'], marks=row['marks']) for row in rows])
            record(actor, 'theory.test_updated' if pk else 'theory.test_created', test, before=before, after={'title': test.title, 'instructions': test.instructions, 'active': test.active, 'pass_percentage': test.pass_percentage, 'questions': [{'question': row['question'].pk, 'position': row['position'], 'marks': row['marks']} for row in rows]})
        messages.success(request, 'Test saved. Assign it to a Course to publish a frozen assessment version.')
        return redirect('theory:test_list')
    return render(request, 'theory/test_form.html', {'form': form, 'formset': formset, 'title': 'Edit Test' if pk else 'Build Test'})


@staff_required
def assignment_create(request):
    initial = {}
    if request.GET.get('test', '').isdigit():
        initial['test'] = request.GET['test']
    form = AssignmentForm(request.POST or None, actor=request.user, initial=initial)
    if request.method == 'POST' and form.is_valid():
        try:
            assignment = assign_test(form.cleaned_data['test'], form.cleaned_data['course'], request.user, form.cleaned_data['title'])
        except ValidationError as exc:
            form.add_error(None, error_message(exc))
        else:
            messages.success(request, 'Test assigned. Questions, answers, marks and the pass threshold are frozen for this assignment.')
            return redirect('theory:assignment_detail', pk=assignment.pk)
    return render(request, 'theory/form.html', {'form': form, 'title': 'Assign Test to Course', 'description': 'Trainees receive one submission for this assignment. Results remain concealed until deliberate release.'})


@login_required
def assignment_detail(request, pk):
    assignment = own_assignment(request, pk)
    attempts = assignment.attempts.filter(state=Attempt.State.SUBMITTED).select_related('trainee').order_by('trainee__last_name', 'trainee__username') if request.user.is_instructor else []
    attempt = assignment.attempts.filter(trainee=request.user).first() if request.user.is_trainee else None
    available = request.user.is_trainee and assignment.active and assignment.course.active
    return render(request, 'theory/assignment_detail.html', {'assignment': assignment, 'attempts': attempts, 'attempt': attempt, 'available': available})


@staff_required
@require_POST
def assignment_active(request, pk):
    if request.POST.get('active') not in ('0', '1'):
        raise PermissionDenied
    with transaction.atomic():
        actor = locked_actor(request.user, instructor=True)
        assignment = get_object_or_404(Assignment.objects.select_for_update(of=('self',)), pk=pk)
        before = {'active': assignment.active}
        assignment.active = request.POST['active'] == '1'
        assignment.save(update_fields=['active'])
        record(actor, 'theory.assignment_availability_changed', assignment, before=before, after={'active': assignment.active})
    messages.success(request, 'Assignment availability updated. Submitted results are preserved.')
    return redirect('theory:assignment_detail', pk=pk)


@login_required
@require_POST
def attempt_start(request, pk):
    assignment = own_assignment(request, pk)
    attempt = start_attempt(assignment, request.user)
    return redirect('theory:attempt_detail' if attempt.state == Attempt.State.SUBMITTED else 'theory:attempt_edit', pk=attempt.pk)


@login_required
def attempt_list(request):
    attempts = Attempt.objects.select_related('assignment', 'assignment__course', 'trainee')
    if request.user.is_instructor:
        attempts = attempts.filter(state=Attempt.State.SUBMITTED)
    else:
        attempts = attempts.filter(trainee=request.user)
    return render(request, 'theory/attempt_list.html', {'page_obj': page(request, attempts)})


@login_required
def attempt_edit(request, pk):
    attempt = get_object_or_404(Attempt.objects.select_related('assignment', 'assignment__course'), pk=pk, trainee=request.user)
    check_available(attempt.assignment, request.user)
    if attempt.state != Attempt.State.DRAFT:
        return redirect('theory:attempt_detail', pk=pk)
    form = AnswerForm(request.POST or None, assignment=attempt.assignment, attempt=attempt)
    if request.method == 'POST' and form.is_valid():
        try:
            save_draft(attempt, request.user, request.POST)
        except ValidationError as exc:
            form.add_error(None, error_message(exc))
        else:
            messages.success(request, 'Draft answers saved.')
            return redirect('theory:attempt_detail' if request.POST.get('review') else 'theory:attempt_edit', pk=pk)
    return render(request, 'theory/attempt_form.html', {'attempt': attempt, 'form': form})


def display_answer(answer, question):
    if not answer:
        return 'Blank'
    if question.kind in (Question.Kind.SINGLE, Question.Kind.MULTIPLE, Question.Kind.BOOLEAN):
        return '; '.join(choice.text for choice in answer.selected_choices.all()) or 'Blank'
    if question.kind == Question.Kind.NUMBER:
        return str(answer.number_value) if answer.number_value is not None else 'Blank'
    return answer.text_value or 'Blank'


@login_required
def attempt_detail(request, pk):
    attempt = visible_attempt(request, pk)
    show_feedback = request.user.is_instructor or attempt.feedback_released
    answers = {answer.question_id: answer for answer in attempt.answers.prefetch_related('selected_choices')}
    rows = []
    for question in attempt.assignment.questions.all():
        answer = answers.get(question.pk)
        row = {'position': question.position, 'prompt': question.prompt, 'submitted': display_answer(answer, question)}
        if show_feedback:
            if question.kind in (Question.Kind.SINGLE, Question.Kind.MULTIPLE, Question.Kind.BOOLEAN):
                expected = '; '.join(question.choices.filter(correct=True).values_list('text', flat=True))
            elif question.kind == Question.Kind.NUMBER:
                expected = f'{question.expected_number} (±{question.tolerance}, inclusive)'
            else:
                expected = '; '.join(question.accepted_answers.values_list('text', flat=True))
            row.update(expected=expected, explanation=question.explanation, marks=question.marks, awarded=answer.awarded_marks if answer else 0, correct=bool(answer and answer.correct))
        rows.append(row)
    editable = attempt.state == Attempt.State.DRAFT and request.user.is_trainee and attempt.trainee_id == request.user.pk and attempt.assignment.course_id == request.user.current_course_id and attempt.assignment.active and attempt.assignment.course.active
    return render(request, 'theory/attempt_detail.html', {'attempt': attempt, 'rows': rows, 'show_feedback': show_feedback, 'editable': editable})


@login_required
def attempt_submit(request, pk):
    attempt = get_object_or_404(Attempt.objects.select_related('assignment', 'assignment__course'), pk=pk, trainee=request.user)
    check_available(attempt.assignment, request.user)
    if request.method == 'GET' and attempt.state == Attempt.State.SUBMITTED:
        return redirect('theory:attempt_detail', pk=pk)
    if request.method == 'POST':
        try:
            submit_attempt(attempt, request.user)
        except ValidationError as exc:
            messages.error(request, error_message(exc))
        else:
            messages.success(request, 'Test submitted. Your answers are locked. Feedback awaits Instructor release.')
        return redirect('theory:attempt_detail', pk=pk)
    return render(request, 'theory/confirm.html', {'title': 'Submit theory Test', 'description': 'Your saved answers will become permanently locked. Unanswered questions receive zero marks. You have one submission for this Course assignment; review your saved answers before confirming.', 'button': 'Submit and lock answers', 'cancel_attempt': attempt})


@staff_required
def release(request, pk):
    assignment = get_object_or_404(Assignment, pk=pk)
    if request.method == 'POST':
        try:
            count = release_results(assignment, request.user)
        except ValidationError as exc:
            messages.error(request, error_message(exc))
        else:
            messages.success(request, f'Released {count} submitted result(s). Future submissions require another deliberate release.')
        return redirect('theory:assignment_detail', pk=pk)
    return render(request, 'theory/confirm.html', {'title': 'Release theory results', 'description': 'Release all currently submitted results in this assignment. Trainees will see their score, correct answers, explanations and pass outcome. Later submissions remain concealed until a subsequent release.', 'button': 'Release submitted results', 'cancel_assignment': assignment})
