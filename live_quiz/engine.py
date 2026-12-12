"""DEEPDALE Live quiz rules and transactional Django-backed state."""

from __future__ import annotations

import secrets
import time
import uuid
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Iterator

from django.db import transaction

MAX_QUESTIONS = 40
MAX_ANSWERS = 6
STATE_VERSION = 1
MODULE_OPTIONS = ("SCC MOD1", "SCC MOD2", "SCC MOD3", "SCC MOD4", "SCC MOD5", "ALS", "SAPC")


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        self.status = status
        self.message = message
        super().__init__(message)


def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def clamp_int(value: Any, minimum: int, maximum: int, default: int) -> int:
    try:
        numeric = int(float(value))
    except (TypeError, ValueError, OverflowError):
        numeric = default
    return max(minimum, min(maximum, numeric))


def clean_text(value: Any, default: str, limit: int) -> str:
    # PostgreSQL JSON cannot represent NUL or unpaired Unicode surrogates.
    text = str(value or "").encode("utf-8", "replace").decode("utf-8").replace("\x00", "").strip()
    return (text or default)[:limit]


def normalize_module(value: Any) -> str:
    text = str(value or "").strip().upper()
    legacy_map = {
        "1": "SCC MOD1",
        "2": "SCC MOD2",
        "3": "SCC MOD3",
        "4": "SCC MOD4",
        "5": "SCC MOD5",
        "MODULE 1": "SCC MOD1",
        "MODULE 2": "SCC MOD2",
        "MODULE 3": "SCC MOD3",
        "MODULE 4": "SCC MOD4",
        "MODULE 5": "SCC MOD5",
    }
    module = legacy_map.get(text, text)
    return module if module in MODULE_OPTIONS else "SCC MOD1"


def module_sort_key(module: str) -> int:
    return MODULE_OPTIONS.index(module) if module in MODULE_OPTIONS else len(MODULE_OPTIONS)


def lesson_quiz_id(module: str, lesson_title: str) -> str:
    module_slug = "".join(character.lower() if character.isalnum() else "-" for character in module)
    module_slug = "-".join(part for part in module_slug.split("-") if part)
    cleaned = "".join(character.lower() if character.isalnum() else "-" for character in lesson_title)
    slug = "-".join(part for part in cleaned.split("-") if part)[:48] or "lesson"
    return f"{module_slug}-{slug}"


def default_quiz() -> dict[str, Any]:
    return normalize_quiz(
        {
            "id": "starter_check",
            "title": "Starter Check",
            "description": "A quick classroom readiness quiz.",
            "module": "SCC MOD1",
            "lessonTitle": "Starter Check",
            "questions": [
                {
                    "text": "Which number is a prime number?",
                    "timeLimitSeconds": 20,
                    "points": 1000,
                    "answers": [
                        {"text": "21", "correct": False},
                        {"text": "29", "correct": True},
                        {"text": "35", "correct": False},
                        {"text": "39", "correct": False},
                    ],
                },
                {
                    "text": "What should a learner do before submitting group work?",
                    "timeLimitSeconds": 25,
                    "points": 1000,
                    "answers": [
                        {"text": "Check the rubric", "correct": True},
                        {"text": "Close the tab", "correct": False},
                        {"text": "Rename everyone", "correct": False},
                        {"text": "Skip the sources", "correct": False},
                    ],
                },
                {
                    "text": "Which item is usually renewable energy?",
                    "timeLimitSeconds": 20,
                    "points": 1000,
                    "answers": [
                        {"text": "Coal", "correct": False},
                        {"text": "Natural gas", "correct": False},
                        {"text": "Solar power", "correct": True},
                        {"text": "Diesel", "correct": False},
                    ],
                },
            ],
        }
    )


def normalize_quiz(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ApiError(HTTPStatus.BAD_REQUEST, "Quiz payload must be an object.")

    raw_questions = raw.get("questions", [])
    if not isinstance(raw_questions, list) or not raw_questions:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Add at least one question.")
    if len(raw_questions) > MAX_QUESTIONS:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"Use {MAX_QUESTIONS} questions or fewer.")

    module = normalize_module(raw.get("module"))
    lesson_title = clean_text(raw.get("lessonTitle") or raw.get("title"), "Untitled Lesson", 120)
    quiz_id = clean_text(raw.get("id"), lesson_quiz_id(module, lesson_title), 80)
    quiz = {
        "id": quiz_id,
        "title": clean_text(raw.get("title"), "Untitled Quiz", 120),
        "description": clean_text(raw.get("description"), "", 240),
        "module": module,
        "lessonTitle": lesson_title,
        "questions": [],
        "updatedAt": now_ms(),
    }

    for question_index, raw_question in enumerate(raw_questions):
        if not isinstance(raw_question, dict):
            raise ApiError(HTTPStatus.BAD_REQUEST, "Each question must be an object.")
        question = normalize_question(raw_question, question_index)
        quiz["questions"].append(question)

    return quiz


def normalize_question(raw: dict[str, Any], question_index: int) -> dict[str, Any]:
    raw_answers = raw.get("answers", [])
    if not isinstance(raw_answers, list):
        raise ApiError(HTTPStatus.BAD_REQUEST, "Question answers must be a list.")

    answers: list[dict[str, Any]] = []
    for answer_index, raw_answer in enumerate(raw_answers[:MAX_ANSWERS]):
        if not isinstance(raw_answer, dict):
            continue
        answer_text = clean_text(raw_answer.get("text"), "", 180)
        if not answer_text:
            continue
        answers.append(
            {
                "id": clean_text(raw_answer.get("id"), f"a{answer_index + 1}", 40),
                "text": answer_text,
                "correct": bool(raw_answer.get("correct", False)),
            }
        )

    if len(answers) < 2:
        raise ApiError(HTTPStatus.BAD_REQUEST, "Each question needs at least two answer choices.")
    if not any(answer["correct"] for answer in answers):
        answers[0]["correct"] = True

    return {
        "id": clean_text(raw.get("id"), f"q{question_index + 1}", 40),
        "text": clean_text(raw.get("text"), f"Question {question_index + 1}", 260),
        "timeLimitSeconds": clamp_int(raw.get("timeLimitSeconds"), 5, 120, 30),
        "points": clamp_int(raw.get("points"), 100, 2000, 1000),
        "answers": answers,
    }


@dataclass
class State:
    """A request-local copy. Only edit_state writes it back to the database."""

    quizzes: dict[str, dict[str, Any]]
    sessions: dict[str, dict[str, Any]]

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> State:
        quizzes = payload.get("quizzes", {})
        sessions = payload.get("sessions", {})
        if "starter_check" not in quizzes:
            starter = default_quiz()
            starter["updatedAt"] = 0
            quizzes[starter["id"]] = starter
        return cls(quizzes=quizzes, sessions=sessions)

    def payload(self) -> dict[str, Any]:
        return {"version": STATE_VERSION, "quizzes": self.quizzes, "sessions": self.sessions}


def read_state() -> State:
    """Read committed state without blocking game polls on an active writer."""
    from .models import LiveState

    payload = LiveState.objects.filter(pk=1).values_list("payload", flat=True).first()
    return State.from_payload(payload or {})


@contextmanager
def edit_state() -> Iterator[State]:
    """Hold the singleton row lock for one mutation across Django workers."""
    from .models import LiveState

    with transaction.atomic():
        row, _ = LiveState.objects.select_for_update().get_or_create(pk=1)
        state = State.from_payload(row.payload)
        yield state
        row.payload = state.payload()
        row.save(update_fields=["payload"])


def make_pin(state: State) -> str:
    active_pins = {session["pin"] for session in state.sessions.values() if session["phase"] != "finished"}
    for _ in range(100):
        pin = f"{secrets.randbelow(1_000_000):06d}"
        if pin not in active_pins:
            return pin
    raise ApiError(HTTPStatus.CONFLICT, "Could not allocate a session PIN.")


def find_session_by_pin(pin: str, state: State) -> dict[str, Any]:
    clean_pin = "".join(character for character in str(pin) if character.isdigit())[:6]
    for session in state.sessions.values():
        if session["pin"] == clean_pin and session["phase"] != "finished":
            return session
    raise ApiError(HTTPStatus.NOT_FOUND, "Session PIN was not found.")


def session_question(session: dict[str, Any]) -> dict[str, Any] | None:
    index = session.get("questionIndex", -1)
    questions = session["quiz"]["questions"]
    if not isinstance(index, int) or index < 0 or index >= len(questions):
        return None
    return questions[index]


def time_remaining_ms(session: dict[str, Any]) -> int:
    question = session_question(session)
    if not question or session["phase"] != "question" or not session.get("roundStartedAt"):
        return 0
    deadline = int(session["roundStartedAt"]) + int(question["timeLimitSeconds"]) * 1000
    return max(0, deadline - now_ms())


def answer_records(session: dict[str, Any], question_index: int | None = None) -> dict[str, Any]:
    index = session.get("questionIndex", -1) if question_index is None else question_index
    return session.setdefault("answers", {}).setdefault(str(index), {})


def _read_answer_records(session: dict[str, Any]) -> dict[str, Any]:
    return session.get("answers", {}).get(str(session.get("questionIndex", -1)), {})


def current_stats(session: dict[str, Any]) -> dict[str, Any]:
    question = session_question(session)
    if not question:
        return {"counts": [], "totalAnswers": 0, "correctAnswers": 0}

    counts = [0 for _ in question["answers"]]
    correct_answers = 0
    records = _read_answer_records(session)
    for record in records.values():
        answer_index = record.get("answerIndex")
        if isinstance(answer_index, int) and 0 <= answer_index < len(counts):
            counts[answer_index] += 1
        if record.get("correct"):
            correct_answers += 1
    return {
        "counts": counts,
        "totalAnswers": len(records),
        "correctAnswers": correct_answers,
    }


def leaderboard(session: dict[str, Any], limit: int | None = None) -> list[dict[str, Any]]:
    players = [
        {
            "id": player["id"],
            "name": player["name"],
            "score": int(player.get("score", 0)),
            "joinedAt": int(player.get("joinedAt", 0)),
        }
        for player in session.get("players", {}).values()
    ]
    players.sort(key=lambda item: (-item["score"], item["joinedAt"], item["name"].lower()))
    if limit:
        return players[:limit]
    return players


def question_for_view(question: dict[str, Any], reveal: bool) -> dict[str, Any]:
    return {
        "id": question["id"],
        "text": question["text"],
        "timeLimitSeconds": question["timeLimitSeconds"],
        "points": question["points"],
        "answers": [
            {
                "id": answer["id"],
                "text": answer["text"],
                **({"correct": answer["correct"]} if reveal else {}),
            }
            for answer in question["answers"]
        ],
    }


def visible_answer(record: dict[str, Any], *, reveal: bool = False) -> dict[str, Any]:
    """Return answer selection without the pre-reveal score or correctness."""
    if reveal:
        return dict(record)
    return {key: record[key] for key in ("playerId", "answerIndex", "responseMs", "answeredAt")}


def snapshot_session(session: dict[str, Any], player_id: str | None = None, *, is_host: bool = False) -> dict[str, Any]:
    """Serialize only visible game data; authorization is decided by the caller."""
    phase = session["phase"]
    reveal_answers = is_host or phase in {"reveal", "finished"}
    question = session_question(session)
    player = session.get("players", {}).get(player_id or "")
    answer = None
    if player and question:
        answer = _read_answer_records(session).get(player["id"])

    players = []
    if is_host:
        records = _read_answer_records(session) if question else {}
        players = [
            {
                "id": item["id"],
                "name": item["name"],
                "score": int(item.get("score", 0)),
                "answered": item["id"] in records,
            }
            for item in session.get("players", {}).values()
        ]
        players.sort(key=lambda item: item["name"].lower())

    stats = None
    if question:
        stats = current_stats(session) if reveal_answers else {"totalAnswers": len(_read_answer_records(session))}
    public_player = None
    if player is not None:
        public_player = {key: player[key] for key in ("id", "name", "joinedAt")}
        if reveal_answers:
            public_player["score"] = player["score"]

    return {
        "id": session["id"],
        "pin": session["pin"],
        "phase": phase,
        "quizTitle": session["quiz"]["title"],
        "questionIndex": session.get("questionIndex", -1),
        "totalQuestions": len(session["quiz"]["questions"]),
        "playerCount": len(session.get("players", {})),
        "serverTime": now_ms(),
        "timeRemainingMs": time_remaining_ms(session),
        "question": question_for_view(question, reveal_answers) if question else None,
        "stats": stats,
        "players": players,
        "leaderboard": leaderboard(session, None if is_host else 5) if reveal_answers else [],
        "player": public_player,
        "playerAnswer": visible_answer(answer, reveal=reveal_answers) if answer else None,
        "host": None,
    }


def create_session(payload: dict[str, Any], state: State, host_user_id: int | None = None) -> dict[str, Any]:
    if "quizId" in payload:
        quiz_id = str(payload["quizId"])
        quiz = state.quizzes.get(quiz_id)
        if not quiz:
            raise ApiError(HTTPStatus.NOT_FOUND, "Quiz was not found.")
        quiz = deepcopy(quiz)
    else:
        quiz = normalize_quiz(payload.get("quiz", {}))

    session_id = new_id("session")
    session = {
        "id": session_id,
        "pin": make_pin(state),
        "hostUserId": host_user_id,
        "phase": "lobby",
        "quiz": quiz,
        "questionIndex": -1,
        "roundStartedAt": None,
        "roundClosedAt": None,
        "players": {},
        "answers": {},
        "createdAt": now_ms(),
        "updatedAt": now_ms(),
    }
    state.sessions[session_id] = session
    return session


def require_session(session_id: str, state: State) -> dict[str, Any]:
    session = state.sessions.get(session_id)
    if not session:
        raise ApiError(HTTPStatus.NOT_FOUND, "Session was not found.")
    return session


def join_session(session: dict[str, Any], name: Any, user_id: int | None = None) -> dict[str, Any]:
    if user_id is not None:
        for player in session["players"].values():
            if player.get("userId") == user_id:
                return player
    if session["phase"] == "finished":
        raise ApiError(HTTPStatus.CONFLICT, "This session has finished.")
    player_name = clean_text(name, "Learner", 40)
    player_id = new_id("player")
    player = {
        "id": player_id,
        "userId": user_id,
        "name": player_name,
        "score": 0,
        "joinedAt": now_ms(),
    }
    session["players"][player_id] = player
    session["updatedAt"] = now_ms()
    return player


def start_round(session: dict[str, Any]) -> None:
    if session["phase"] == "finished":
        raise ApiError(HTTPStatus.CONFLICT, "This session has already finished.")
    session["questionIndex"] = 0
    session["phase"] = "question"
    session["roundStartedAt"] = now_ms()
    session["roundClosedAt"] = None
    session["updatedAt"] = now_ms()
    session.setdefault("answers", {}).setdefault("0", {})


def reveal_round(session: dict[str, Any]) -> None:
    if session["phase"] not in {"question", "reveal"}:
        raise ApiError(HTTPStatus.CONFLICT, "There is no active question to reveal.")
    session["phase"] = "reveal"
    session["roundClosedAt"] = now_ms()
    session["updatedAt"] = now_ms()


def next_round(session: dict[str, Any]) -> None:
    if session["phase"] == "lobby":
        start_round(session)
        return
    if session["phase"] == "finished":
        raise ApiError(HTTPStatus.CONFLICT, "This session has already finished.")
    next_index = int(session.get("questionIndex", -1)) + 1
    if next_index >= len(session["quiz"]["questions"]):
        finish_session(session)
        return
    session["questionIndex"] = next_index
    session["phase"] = "question"
    session["roundStartedAt"] = now_ms()
    session["roundClosedAt"] = None
    session["updatedAt"] = now_ms()
    session.setdefault("answers", {}).setdefault(str(next_index), {})


def finish_session(session: dict[str, Any]) -> None:
    session["phase"] = "finished"
    session["roundClosedAt"] = now_ms()
    session["updatedAt"] = now_ms()


def submit_answer(session: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    player_id = str(payload.get("playerId", ""))
    player = session.get("players", {}).get(player_id)
    if not player:
        raise ApiError(HTTPStatus.NOT_FOUND, "Player was not found.")
    if session["phase"] != "question":
        raise ApiError(HTTPStatus.CONFLICT, "Answers are not open right now.")
    if time_remaining_ms(session) <= 0:
        raise ApiError(HTTPStatus.CONFLICT, "The question timer has expired.")

    question = session_question(session)
    if not question:
        raise ApiError(HTTPStatus.CONFLICT, "No active question.")

    records = answer_records(session)
    if player_id in records:
        return records[player_id]

    answer_index = payload.get("answerIndex")
    if type(answer_index) is not int or not 0 <= answer_index < len(question["answers"]):
        raise ApiError(HTTPStatus.BAD_REQUEST, "Choose a valid answer for the current question.")
    answer = question["answers"][answer_index]
    elapsed = max(0, now_ms() - int(session["roundStartedAt"]))
    limit_ms = max(1, int(question["timeLimitSeconds"]) * 1000)
    remaining_fraction = max(0.0, 1.0 - (elapsed / limit_ms))
    is_correct = bool(answer["correct"])
    score = int(question["points"] * (0.5 + 0.5 * remaining_fraction)) if is_correct else 0

    record = {
        "playerId": player_id,
        "answerIndex": answer_index,
        "correct": is_correct,
        "score": score,
        "responseMs": elapsed,
        "answeredAt": now_ms(),
    }
    records[player_id] = record
    player["score"] = int(player.get("score", 0)) + score
    session["updatedAt"] = now_ms()
    return record
