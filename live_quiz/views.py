import json
import re
from functools import wraps
from http import HTTPStatus
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, RequestDataTooBig
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from . import engine

MAX_JSON_BYTES = 1_000_000
HOST_ACTIONS = {
    'start': engine.start_round, 'reveal': engine.reveal_round,
    'next': engine.next_round, 'finish': engine.finish_session,
}


def can_participate(user):
    return user.is_instructor or user.is_trainee


@login_required
def launch(request):
    if not can_participate(request.user):
        raise PermissionDenied
    return redirect('live_quiz:host' if request.user.is_instructor else 'live_quiz:trainee')


@never_cache
@login_required
@ensure_csrf_cookie
def host_page(request):
    if not request.user.is_instructor:
        raise PermissionDenied
    return render(request, 'live_quiz/host.html')


@never_cache
@login_required
@ensure_csrf_cookie
def trainee_page(request):
    if not can_participate(request.user):
        raise PermissionDenied
    return render(request, 'live_quiz/trainee.html')


def json_api(methods, *, host_only=False):
    def decorate(view):
        @never_cache
        @require_http_methods(methods)
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            try:
                if not request.user.is_authenticated:
                    raise engine.ApiError(HTTPStatus.UNAUTHORIZED, 'Sign in to Deepdale to use Live.')
                if request.method == 'GET':
                    check_role(request.user, host_only)
                    return view(request, *args, **kwargs)
                with transaction.atomic():
                    # Lock the account first, then Live state, so role changes and
                    # deactivation cannot race against a Live write.
                    user_model = get_user_model()
                    try:
                        request.user = user_model.objects.select_for_update().get(pk=request.user.pk)
                    except user_model.DoesNotExist:
                        raise engine.ApiError(HTTPStatus.FORBIDDEN, 'Account is unavailable.') from None
                    check_role(request.user, host_only)
                    return view(request, *args, **kwargs)
            except engine.ApiError as error:
                return JsonResponse({'error': error.message}, status=error.status)
        return wrapped
    return decorate


def check_role(user, host_only):
    allowed = user.is_instructor if host_only else can_participate(user)
    if not user.is_active or user.must_change_password or not allowed:
        raise engine.ApiError(HTTPStatus.FORBIDDEN, 'Your Deepdale account cannot perform this action.')


def json_body(request):
    try:
        if int(request.META.get('CONTENT_LENGTH') or 0) > MAX_JSON_BYTES:
            raise RequestDataTooBig
        raw = request.body
    except RequestDataTooBig:
        raise engine.ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, 'Payload is too large.') from None
    except ValueError:
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'Invalid request length.') from None
    if len(raw) > MAX_JSON_BYTES:
        raise engine.ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, 'Payload is too large.')
    try:
        value = json.loads(raw or b'{}')
    except (ValueError, RecursionError):
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'Payload must be valid JSON.') from None
    if not isinstance(value, dict):
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'Payload must be an object.')
    return value


def checked_pin(value):
    pin = str(value).strip()
    if not re.fullmatch(r'[0-9]{6}', pin):
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'Enter the six-digit session PIN.')
    return pin


def require_owner(user, session):
    if not user.is_instructor or session.get('hostUserId') != user.pk:
        raise engine.ApiError(HTTPStatus.FORBIDDEN, 'Only this room’s host can use its controls.')


def participant(session, user):
    for player in session['players'].values():
        if player.get('userId') == user.pk:
            return player
    raise engine.ApiError(HTTPStatus.FORBIDDEN, 'Join the room with its PIN first.')


def room_links(session):
    return {
        'hostUrl': reverse('live_quiz:host') + '?' + urlencode({'session': session['id']}),
        'joinUrl': reverse('live_quiz:trainee') + '?' + urlencode({'pin': session['pin']}),
    }


def host_snapshot(session):
    snapshot = engine.snapshot_session(session, is_host=True)
    snapshot['host'] = room_links(session)
    return snapshot


@json_api(['GET'])
def api_root(request):
    return JsonResponse({'status': 'ok'})


@json_api(['GET', 'POST'], host_only=True)
def quizzes(request):
    if request.method == 'GET':
        entries = [{
            'id': quiz['id'], 'title': quiz['title'], 'description': quiz['description'],
            'module': quiz['module'], 'lessonTitle': quiz['lessonTitle'],
            'questionCount': len(quiz['questions']), 'updatedAt': quiz['updatedAt'],
        } for quiz in engine.read_state().quizzes.values() if quiz['id'] != 'starter_check']
        entries.sort(key=lambda item: (engine.module_sort_key(item['module']), item['lessonTitle'].casefold(), item['title'].casefold()))
        return JsonResponse({'quizzes': entries})

    quiz = engine.normalize_quiz(json_body(request))
    if quiz['id'] == 'starter_check':
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'The starter quiz cannot be overwritten.')
    if not all(c.isalnum() or c in '-_' for c in quiz['id']):
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'The quiz identifier is invalid.')
    with engine.edit_state() as state:
        state.quizzes[quiz['id']] = quiz
    return JsonResponse({'quiz': quiz}, status=HTTPStatus.CREATED)


@json_api(['GET', 'DELETE'], host_only=True)
def quiz_detail(request, quiz_id):
    if request.method == 'GET':
        quiz = engine.read_state().quizzes.get(quiz_id)
        if quiz is None:
            raise engine.ApiError(HTTPStatus.NOT_FOUND, 'Quiz was not found.')
        return JsonResponse({'quiz': quiz})

    if quiz_id == 'starter_check':
        raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'The starter quiz cannot be deleted.')
    with engine.edit_state() as state:
        if state.quizzes.pop(quiz_id, None) is None:
            raise engine.ApiError(HTTPStatus.NOT_FOUND, 'Quiz was not found.')
    return JsonResponse({'deleted': True, 'quizId': quiz_id})


@json_api(['POST'], host_only=True)
def sessions(request):
    payload = json_body(request)
    with engine.edit_state() as state:
        session = engine.create_session(payload, state, host_user_id=request.user.pk)
        snapshot = host_snapshot(session)
    return JsonResponse({
        'sessionId': session['id'], 'pin': session['pin'], 'session': snapshot, **room_links(session),
    }, status=HTTPStatus.CREATED)


@json_api(['GET'])
def session_pin(request, pin):
    session = engine.find_session_by_pin(checked_pin(pin), engine.read_state())
    return JsonResponse({'session': {
        'pin': session['pin'], 'phase': session['phase'], 'quizTitle': session['quiz']['title'],
        'playerCount': len(session['players']),
    }})


@json_api(['GET'])
def session_detail(request, session_id):
    session = engine.require_session(session_id, engine.read_state())
    if request.GET.get('view') == 'host':
        require_owner(request.user, session)
        snapshot = host_snapshot(session)
    else:
        player = participant(session, request.user)
        snapshot = engine.snapshot_session(session, player_id=player['id'])
    return JsonResponse({'session': snapshot})


@json_api(['POST'])
def join(request):
    pin = checked_pin(json_body(request).get('pin', ''))
    name = request.user.get_full_name() or request.user.username
    with engine.edit_state() as state:
        session = engine.find_session_by_pin(pin, state)
        player = engine.join_session(session, name, user_id=request.user.pk)
        snapshot = engine.snapshot_session(session, player_id=player['id'])
    return JsonResponse({'player': snapshot['player'], 'session': snapshot}, status=HTTPStatus.CREATED)


@json_api(['POST'])
def session_action(request, session_id, action):
    payload = json_body(request)
    with engine.edit_state() as state:
        session = engine.require_session(session_id, state)
        if action == 'answer':
            player = participant(session, request.user)
            choice = payload.get('answerIndex')
            question = engine.session_question(session)
            if type(choice) is not int or choice < 0 or (question and choice >= len(question['answers'])):
                raise engine.ApiError(HTTPStatus.BAD_REQUEST, 'Choose one of the listed answers.')
            expected_round = payload.get('questionIndex')
            if expected_round is not None and expected_round != session['questionIndex']:
                raise engine.ApiError(HTTPStatus.CONFLICT, 'This question is no longer active.')
            engine.submit_answer(session, {'playerId': player['id'], 'answerIndex': choice})
            snapshot = engine.snapshot_session(session, player_id=player['id'])
            return JsonResponse({'answer': snapshot['playerAnswer'], 'session': snapshot})

        require_owner(request.user, session)
        handler = HOST_ACTIONS.get(action)
        if handler is None:
            raise engine.ApiError(HTTPStatus.NOT_FOUND, 'Action was not found.')
        handler(session)
        snapshot = host_snapshot(session)
    return JsonResponse({'session': snapshot})
