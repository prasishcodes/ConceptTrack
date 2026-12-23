"""AI study assistant: explains a concept, never scores. No student name or account detail is sent."""
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings
from django.utils import timezone

from .analytics import recurring_misconceptions
from .models import AssistantExchange, ExamAttempt

HISTORY = 6  # earlier exchanges sent along for context
QUIZ_LOCK_SECONDS = 30 * 60
logger = logging.getLogger(__name__)


class AssistantError(Exception):
    pass


def lock_reason(request):
    """Why the assistant is unavailable right now, or an empty string."""
    # shortcut: the quiz lock lives in the session, store it per student if second devices become a problem
    started = request.session.get("quiz_started", 0)
    if timezone.now().timestamp() - started < QUIZ_LOCK_SECONDS:
        return "The assistant is switched off while you have a quiz open. Submit or leave the quiz to use it."
    running = ExamAttempt.objects.filter(student=request.user, submitted_at=None).select_related("exam")
    if any(timezone.now() < a.deadline for a in running):
        return "The assistant is switched off while you are sitting an exam."
    return ""


def build_request(student, concept, question):
    flagged = recurring_misconceptions(student, concept)
    system = (
        "You are a study assistant for an undergraduate programming course. Guide the student towards the "
        "answer with explanations, hints and small worked examples that differ from their question. Do not "
        "give the final answer to a quiz, exam or assignment question, even when asked directly. Stay on "
        "the concept below and say so when a question is outside it. Reply in plain text without Markdown, "
        "in at most 200 words.\n\n"
        f"Concept: {concept.name}\nTeacher's description: {concept.description or 'none given'}\n"
    )
    if flagged:
        system += "This student keeps showing these misconceptions, so address them where relevant:\n"
        system += "\n".join(f"- {m.label}: {m.description}" for m, _ in flagged)
    messages = []
    earlier = AssistantExchange.objects.filter(student=student, concept=concept).order_by("-asked_at")[:HISTORY]
    for exchange in reversed(earlier):
        messages += [
            {"role": "user", "content": exchange.question},
            {"role": "assistant", "content": exchange.answer},
        ]
    messages.append({"role": "user", "content": question})
    return {"model": settings.ASSISTANT_MODEL, "max_tokens": 4096, "system": system, "messages": messages}


def ask(student, concept, question):
    if not settings.ANTHROPIC_API_KEY:
        raise AssistantError("The study assistant has not been set up on this server yet.")
    request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(build_request(student, concept, question)).encode(),
        headers={
            "x-api-key": settings.ANTHROPIC_API_KEY,
            "anthropic-version": "2026-10-21",
            "content-type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            reply = json.load(response)
    except urllib.error.HTTPError as error:
        logger.error("Assistant request failed: %s %s", error.code, error.read()[:500])
        raise AssistantError("The study assistant could not answer right now. Try again in a minute.") from error
    except (OSError, ValueError) as error:
        logger.error("Assistant request failed: %s", error)
        raise AssistantError("The study assistant could not be reached. Check the connection and try again.") from error
    answer = "".join(b["text"] for b in reply.get("content", []) if b.get("type") == "text").strip()
    if reply.get("stop_reason") == "refusal" or not answer:
        raise AssistantError("The study assistant declined that question. Try asking it another way.")
    return AssistantExchange.objects.create(student=student, concept=concept, question=question, answer=answer)
