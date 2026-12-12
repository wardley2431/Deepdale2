"""Theory assessments use relational snapshots and entirely automatic marking."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from audit.services import record
from training.models import Course
from .forms import AnswerForm, normalized_text
from .models import Answer, Assignment, AssignmentAcceptedAnswer, AssignmentChoice, AssignmentQuestion, Attempt, Question, Test


def locked_actor(actor, instructor=False):
    if not actor or not actor.is_authenticated or not actor.pk:
        raise PermissionDenied
    try:
        actor = get_user_model().objects.select_for_update(of=('self',)).get(pk=actor.pk)
    except get_user_model().DoesNotExist:
        raise PermissionDenied
    if not actor.is_active or (instructor and not actor.is_instructor):
        raise PermissionDenied
    return actor


def validate_question(question):
    question.full_clean()
    choices = list(question.choices.all())
    if question.kind in (Question.Kind.SINGLE, Question.Kind.MULTIPLE, Question.Kind.BOOLEAN):
        correct_count = sum(choice.correct for choice in choices)
        if not 2 <= len(choices) <= 8 or not correct_count:
            raise ValidationError(f'Question {question.pk} needs 2–8 choices and a correct answer.')
        if question.kind != Question.Kind.MULTIPLE and correct_count != 1:
            raise ValidationError(f'Question {question.pk} needs exactly one correct answer.')
        if question.kind == Question.Kind.BOOLEAN and [choice.text for choice in choices] != ['True', 'False']:
            raise ValidationError('True/false questions must have True and False choices.')
    elif question.kind == Question.Kind.NUMBER and question.expected_number is None:
        raise ValidationError('Numerical questions require an expected answer.')
    elif question.kind == Question.Kind.TEXT and not question.accepted_answers.exists():
        raise ValidationError('Short-text questions require at least one accepted answer.')


@transaction.atomic
def assign_test(test, course, actor, title=''):
    actor = locked_actor(actor, instructor=True)
    test = Test.objects.select_for_update(of=('self',)).get(pk=test.pk)
    course = Course.objects.select_for_update(of=('self',)).get(pk=course.pk)
    if not test.active or not course.active:
        raise ValidationError('Assign an active Test to an active Course.')
    links = list(test.questions.select_related('question').order_by('position', 'pk'))
    if not 1 <= len(links) <= 100:
        raise ValidationError('A Test must contain 1–100 questions.')
    bank = {question.pk: question for question in Question.objects.select_for_update(of=('self',)).filter(pk__in=[link.question_id for link in links]).order_by('pk')}
    for link in links:
        link.full_clean()
        validate_question(bank[link.question_id])
    assignment = Assignment.objects.create(test=test, course=course, title=title.strip() or test.title, instructions=test.instructions, pass_percentage=test.pass_percentage, creator=actor)
    for position, link in enumerate(links, 1):
        source = bank[link.question_id]
        question = AssignmentQuestion.objects.create(assignment=assignment, source_question=source, position=position, prompt=source.prompt, kind=source.kind, explanation=source.explanation, marks=link.marks, expected_number=source.expected_number, tolerance=source.tolerance, case_sensitive=source.case_sensitive)
        AssignmentChoice.objects.bulk_create([AssignmentChoice(question=question, position=choice.position, text=choice.text, correct=choice.correct) for choice in source.choices.all()])
        AssignmentAcceptedAnswer.objects.bulk_create([AssignmentAcceptedAnswer(question=question, text=value.text) for value in source.accepted_answers.all()])
    record(actor, 'theory.assignment_created', assignment, after={'test': test.pk, 'course': course.pk, 'questions': len(links), 'pass_percentage': assignment.pass_percentage})
    return assignment


def check_available(assignment, actor):
    if not actor.is_trainee or actor.current_course_id != assignment.course_id or not assignment.active or not assignment.course.active:
        raise PermissionDenied('This assessment is not available in your current active Course.')


@transaction.atomic
def start_attempt(assignment, actor):
    actor = locked_actor(actor)
    assignment = Assignment.objects.select_for_update(of=('self',)).select_related('course').get(pk=assignment.pk)
    check_available(assignment, actor)
    attempt, created = Attempt.objects.get_or_create(assignment=assignment, trainee=actor)
    if created:
        record(actor, 'theory.attempt_started', attempt, after={'state': 'draft', 'assignment': assignment.pk})
    return attempt


def locked_attempt(attempt, actor):
    assignment = Assignment.objects.select_for_update(of=('self',)).select_related('course').get(pk=attempt.assignment_id)
    attempt = Attempt.objects.select_for_update(of=('self',)).get(pk=attempt.pk)
    if attempt.trainee_id != actor.pk:
        raise PermissionDenied
    check_available(assignment, actor)
    if attempt.state != Attempt.State.DRAFT:
        raise ValidationError('This submission is locked. Each assignment permits one submission.')
    return assignment, attempt


@transaction.atomic
def save_draft(attempt, actor, data):
    actor = locked_actor(actor)
    assignment, attempt = locked_attempt(attempt, actor)
    form = AnswerForm(data, assignment=assignment, attempt=attempt)
    if not form.is_valid():
        raise ValidationError('Correct the highlighted answers before saving.')
    for question in form.questions:
        value = form.cleaned_data[f'q_{question.pk}']
        answer, _ = Answer.objects.get_or_create(attempt=attempt, question=question)
        answer.number_value = value if question.kind == Question.Kind.NUMBER else None
        answer.text_value = value if question.kind == Question.Kind.TEXT else ''
        answer.save()
        if question.kind == Question.Kind.MULTIPLE:
            answer.selected_choices.set(question.choices.filter(pk__in=value))
        elif question.kind in (Question.Kind.SINGLE, Question.Kind.BOOLEAN):
            answer.selected_choices.set(question.choices.filter(pk=value) if value else [])
        else:
            answer.selected_choices.clear()
    record(actor, 'theory.draft_saved', attempt, after={'answers': len(form.questions)})
    return attempt


def score_answer(question, answer):
    """Inclusive tolerance, exact option set, or accepted normalized short text."""
    if question.kind in (Question.Kind.SINGLE, Question.Kind.MULTIPLE, Question.Kind.BOOLEAN):
        expected = {choice.pk for choice in question.choices.all() if choice.correct}
        submitted = set(answer.selected_choices.values_list('pk', flat=True))
        correct = bool(expected) and submitted == expected
    elif question.kind == Question.Kind.NUMBER:
        correct = answer.number_value is not None and question.expected_number is not None and abs(answer.number_value - question.expected_number) <= question.tolerance
    else:
        submitted = normalized_text(answer.text_value, question.case_sensitive)
        correct = bool(submitted) and submitted in {normalized_text(value.text, question.case_sensitive) for value in question.accepted_answers.all()}
    return bool(correct), question.marks if correct else Decimal('0')


@transaction.atomic
def submit_attempt(attempt, actor):
    actor = locked_actor(actor)
    assignment, attempt = locked_attempt(attempt, actor)
    total, awarded = Decimal('0'), Decimal('0')
    questions = list(assignment.questions.prefetch_related('choices', 'accepted_answers'))
    if not questions:
        raise ValidationError('This assessment has no questions.')
    for question in questions:
        answer, _ = Answer.objects.get_or_create(attempt=attempt, question=question)
        answer.correct, answer.awarded_marks = score_answer(question, answer)
        answer.save(update_fields=['correct', 'awarded_marks'])
        total += question.marks
        awarded += answer.awarded_marks
    if total <= 0:
        raise ValidationError('This assessment has no available marks.')
    attempt.state = Attempt.State.SUBMITTED
    attempt.submitted_at = timezone.now()
    attempt.released_at = None
    attempt.total_available = total
    attempt.total_awarded = awarded
    attempt.percentage = (awarded / total * 100).quantize(Decimal('0.001'))
    attempt.pass_percentage = assignment.pass_percentage
    attempt.save()
    record(actor, 'theory.attempt_submitted', attempt, after={'state': attempt.state, 'assignment': assignment.pk})
    return attempt


@transaction.atomic
def release_results(assignment, actor, attempt_id=None):
    actor = locked_actor(actor, instructor=True)
    assignment = Assignment.objects.select_for_update(of=('self',)).get(pk=assignment.pk)
    attempts = Attempt.objects.select_for_update(of=('self',)).filter(assignment=assignment, state=Attempt.State.SUBMITTED, released_at__isnull=True)
    if attempt_id is not None:
        attempts = attempts.filter(pk=attempt_id)
    attempts = list(attempts.order_by('pk'))
    if not attempts:
        raise ValidationError('There are no unreleased submitted results to release.')
    released_at = timezone.now()
    for attempt in attempts:
        attempt.released_at = released_at
        attempt.save(update_fields=['released_at'])
    assignment.released_at = released_at
    assignment.save(update_fields=['released_at'])
    record(actor, 'theory.results_released', assignment, after={'count': len(attempts), 'attempt_ids': [attempt.pk for attempt in attempts]})
    return len(attempts)
