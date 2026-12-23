"""What students do: slides, quizzes, flags, exams, assignments, the assistant and ratings."""
import random

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import analytics, assistant
from .access import concept_for, current_subject, student_only, tutor_for
from .forms import SubmissionForm
from .models import (
    AssistantExchange,
    Assignment,
    ConceptPrerequisite,
    ConfusionFlag,
    DifficultyLevel,
    Exam,
    ExamAttempt,
    Intervention,
    InterventionRating,
    LectureMaterial,
    QuizAttempt,
    SlidePromptLog,
    Submission,
    VideoProgress,
)


def practice_questions(concept, level):
    return (
        concept.questions.filter(
            difficulty=level, is_exam_bank=False, is_followup=False, options__is_correct=True
        )
        .distinct()
        .prefetch_related("options__misconception")
        .order_by("id")
    )


def with_shuffled_options(questions):
    questions = list(questions)
    for q in questions:
        q.shuffled = random.sample(list(q.options.all()), len(q.options.all()))
    return questions


def picks_from(request, questions):
    return {q.pk: request.POST.get(f"question_{q.pk}") for q in questions}


@student_only
def concept_detail(request, concept_id):
    concept = concept_for(request.user, concept_id)
    if request.method == "POST":
        flag = ConfusionFlag.objects.filter(student=request.user, concept=concept, resolved=False).first()
        flag = flag or ConfusionFlag(student=request.user, concept=concept)
        flag.note, flag.flagged_at = request.POST.get("note", "").strip()[:255], timezone.now()
        flag.save()
        messages.success(request, "Flagged. Your teacher sees it on the class confusion map")
        return redirect("courses:student_concept_detail", concept.pk)

    required = [link.requires for link in ConceptPrerequisite.objects.filter(concept=concept).select_related("requires")]
    scores = analytics.student_scores(request.user, required + [concept])
    level = analytics.recommended_level(request.user, concept)
    place = analytics.LEVELS.index(level)
    received = Intervention.objects.filter(concept=concept).filter(Q(student=None) | Q(student=request.user))
    rated = dict(
        InterventionRating.objects.filter(student=request.user, intervention__in=received).values_list(
            "intervention_id", "stars"
        )
    )
    return render(
        request,
        "courses/student_concept_detail.html",
        {
            "concept": concept,
            "required": [
                {"concept": c, "score": scores.get(c.pk), "band": analytics.band(scores.get(c.pk))} for c in required
            ],
            "score": scores.get(concept.pk),
            "band": analytics.band(scores.get(concept.pk)),
            "snapshot": concept.score_snapshots.filter(student=request.user).first(),
            "levels": [
                {
                    "value": value,
                    "label": value.label,
                    "open": i <= place,
                    "recommended": i == place,
                    "count": practice_questions(concept, value).count(),
                }
                for i, value in enumerate(analytics.LEVELS)
            ],
            "misconceptions": analytics.recurring_misconceptions(request.user, concept),
            "materials": concept.materials.exclude(uploaded_file="").exclude(uploaded_file=None),
            "flag": ConfusionFlag.objects.filter(student=request.user, concept=concept, resolved=False).first(),
            "followups": [f for f in analytics.pending_followups(request.user) if f.concept_id == concept.pk],
            "interventions": [{"item": i, "stars": rated.get(i.pk)} for i in received.select_related("teacher")[:5]],
            "tutor": tutor_for(request.user, concept.subject),
            "attempts": request.user.quiz_attempts.filter(concept=concept)[:5],
        },
    )


# Slides


@student_only
def slides(request, material_id):
    material = get_object_or_404(LectureMaterial.objects.select_related("concept"), pk=material_id)
    concept = concept_for(request.user, material.concept_id)
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in ("TAKEN", "SKIPPED"):
            return HttpResponse(status=400)
        SlidePromptLog.objects.create(student=request.user, concept=concept, action=action)
        if action == "TAKEN":
            return redirect("courses:quiz", concept.pk)
        following = concept.subject.concepts.filter(order__gt=concept.order).first()
        return redirect("courses:student_concept_detail", (following or concept).pk)
    progress = VideoProgress.objects.filter(student=request.user, material=material).first()
    return render(
        request,
        "courses/slides.html",
        {
            "material": material,
            "concept": concept,
            "resume_at": progress.seconds if progress else 0,
            "others": concept.materials.exclude(pk=material.pk).exclude(uploaded_file="").exclude(uploaded_file=None),
        },
    )


@student_only
@require_POST
def video_progress(request, material_id):
    material = get_object_or_404(LectureMaterial, pk=material_id)
    concept_for(request.user, material.concept_id)
    seconds = request.POST.get("seconds", "")
    if not seconds.isdigit() or int(seconds) > 24 * 60 * 60:
        return HttpResponse(status=400)
    VideoProgress.objects.update_or_create(
        student=request.user, material=material, defaults={"seconds": int(seconds)}
    )
    return HttpResponse(status=204)


# Quizzes


@student_only
def quiz(request, concept_id):
    concept = concept_for(request.user, concept_id)
    recommended = analytics.recommended_level(request.user, concept)
    level = request.POST.get("difficulty") or request.GET.get("difficulty") or recommended
    if level not in DifficultyLevel.values or analytics.LEVELS.index(level) > analytics.LEVELS.index(recommended):
        level = recommended
    questions = practice_questions(concept, level)
    if request.method == "POST":
        request.session.pop("quiz_started", None)
        if request.POST.get("action") == "leave" or not questions:
            return redirect("courses:student_concept_detail", concept.pk)
        attempt = analytics.record_attempt(
            request.user, concept, questions, picks_from(request, questions), level
        )
        return redirect("courses:quiz_result", attempt.pk)
    if questions:
        request.session["quiz_started"] = timezone.now().timestamp()
    return render(
        request,
        "courses/quiz.html",
        {
            "concept": concept,
            "questions": with_shuffled_options(questions),
            "level": level,
            "title": f"{DifficultyLevel(level).label} quiz",
        },
    )


@student_only
def followup_quiz(request, intervention_id):
    intervention = next((f for f in analytics.pending_followups(request.user) if f.pk == intervention_id), None)
    if intervention is None:
        messages.info(request, "That follow-up quiz is closed or already done")
        return redirect("courses:dashboard")
    concept = intervention.concept
    questions = (
        concept.questions.filter(is_followup=True, options__is_correct=True)
        .distinct()
        .prefetch_related("options__misconception")
    )
    if request.method == "POST":
        request.session.pop("quiz_started", None)
        if request.POST.get("action") == "leave" or not questions:
            return redirect("courses:student_concept_detail", concept.pk)
        level = analytics.recommended_level(request.user, concept)
        try:
            attempt = analytics.record_attempt(
                request.user, concept, questions, picks_from(request, questions), level, followup=intervention
            )
        except IntegrityError:  # submitted twice at once, the first one counted
            return redirect("courses:dashboard")
        return redirect("courses:quiz_result", attempt.pk)
    if questions:
        request.session["quiz_started"] = timezone.now().timestamp()
    return render(
        request,
        "courses/quiz.html",
        {
            "concept": concept,
            "questions": with_shuffled_options(questions),
            "title": "Follow-up quiz",
            "intervention": intervention,
        },
    )


@student_only
def quiz_result(request, attempt_id):
    attempt = get_object_or_404(
        QuizAttempt.objects.select_related("concept__subject"), pk=attempt_id, student=request.user, exam_attempt=None
    )
    answers = attempt.answers.select_related("question", "selected_option__misconception").prefetch_related(
        "question__options"
    )
    improvement = None
    if attempt.is_post_intervention:
        improvement = request.user.improvement_records.filter(
            intervention__concept=attempt.concept, measured_at=attempt.submitted_at
        ).first()
    return render(
        request,
        "courses/quiz_result.html",
        {
            "attempt": attempt,
            "answers": answers,
            "correct": sum(a.is_correct for a in answers),
            "improvement": improvement,
            "level": DifficultyLevel(analytics.recommended_level(request.user, attempt.concept)).label,
            "recurring": analytics.recurring_misconceptions(request.user, attempt.concept),
            "material": attempt.concept.materials.exclude(uploaded_file="").exclude(uploaded_file=None).first(),
        },
    )


# Exams


@student_only
def exams(request):
    subject = current_subject(request)
    taken = {a.exam_id: a for a in request.user.exam_attempts.filter(exam__subject=subject)}
    rows = [{"exam": e, "attempt": taken.get(e.pk)} for e in Exam.objects.filter(subject=subject)]
    return render(request, "courses/exams.html", {"subject": subject, "rows": rows})


@student_only
def exam_take(request, exam_id):
    exam = get_object_or_404(Exam.objects.filter(subject__enrolments__student=request.user), pk=exam_id)
    attempt = ExamAttempt.objects.filter(exam=exam, student=request.user).first()
    if attempt and attempt.submitted_at:
        return redirect("courses:exam_result", exam.pk)
    if request.method == "POST" and request.POST.get("action") == "start":
        if not exam.is_open:
            messages.error(request, "This exam is not open")
        elif attempt is None:
            ExamAttempt.objects.get_or_create(exam=exam, student=request.user)
        return redirect("courses:exam_take", exam.pk)
    if attempt is None:
        return render(request, "courses/exam_start.html", {"exam": exam, "count": exam.questions.count()})

    questions = list(
        exam.questions.select_related("concept").prefetch_related("options__misconception").order_by("id")
    )
    if request.method == "POST":
        with transaction.atomic():
            now = timezone.now()
            # claims the attempt, so a second submission cannot be marked as well
            if ExamAttempt.objects.filter(pk=attempt.pk, submitted_at=None).update(submitted_at=now):
                picks = picks_from(request, questions)
                results = []
                for concept in dict.fromkeys(q.concept for q in questions):
                    results.append(
                        analytics.record_attempt(
                            request.user,
                            concept,
                            [q for q in questions if q.concept == concept],
                            picks,
                            DifficultyLevel.MEDIUM,
                            exam_attempt=attempt,
                            at=now,
                        )
                    )
                correct = sum(r.answers.filter(is_correct=True).count() for r in results)
                ExamAttempt.objects.filter(pk=attempt.pk).update(score=round(100 * correct / len(questions), 1))
        return redirect("courses:exam_result", exam.pk)
    random.Random(attempt.pk).shuffle(questions)
    return render(
        request,
        "courses/exam_take.html",
        {
            "exam": exam,
            "attempt": attempt,
            "questions": with_shuffled_options(questions),
            "seconds_left": max(0, int((attempt.deadline - timezone.now()).total_seconds())),
        },
    )


@student_only
def exam_result(request, exam_id):
    attempt = get_object_or_404(
        ExamAttempt.objects.select_related("exam"), exam_id=exam_id, student=request.user, submitted_at__isnull=False
    )
    results = attempt.concept_results.select_related("concept").order_by("score")
    return render(
        request,
        "courses/exam_result.html",
        {
            "attempt": attempt,
            "results": [{"concept": r.concept, "score": r.score, "band": analytics.band(r.score)} for r in results],
            # answers stay hidden until nobody can sit the exam any more
            "answers": [
                a
                for r in results
                for a in r.answers.select_related("question", "selected_option").prefetch_related("question__options")
            ]
            if attempt.exam.is_closed
            else None,
        },
    )


# Assignments


@student_only
def assignments(request):
    subject = current_subject(request)
    handed_in = {s.assignment_id: s for s in request.user.submissions.filter(assignment__subject=subject)}
    rows = [
        {"assignment": a, "submission": handed_in.get(a.pk)} for a in Assignment.objects.filter(subject=subject)
    ]
    return render(request, "courses/assignments.html", {"subject": subject, "rows": rows, "now": timezone.now()})


@student_only
def assignment_detail(request, assignment_id):
    assignment = get_object_or_404(Assignment.objects.filter(subject__enrolments__student=request.user), pk=assignment_id)
    submission = Submission.objects.filter(assignment=assignment, student=request.user).first()
    is_open = timezone.now() <= assignment.due_at and (submission is None or submission.marks is None)
    form = SubmissionForm(request.POST or None, request.FILES or None, instance=submission)
    if request.method == "POST":
        if not is_open:
            messages.error(request, "This assignment no longer takes submissions")
            return redirect("courses:assignment_detail", assignment.pk)
        if form.is_valid():
            saved = form.save(commit=False)
            saved.assignment, saved.student, saved.submitted_at = assignment, request.user, timezone.now()
            saved.save()
            messages.success(request, "Submitted. You can replace it until the deadline")
            return redirect("courses:assignment_detail", assignment.pk)
    return render(
        request,
        "courses/assignment_detail.html",
        {"assignment": assignment, "submission": submission, "form": form, "is_open": is_open},
    )


# Assistant and ratings


@student_only
def assistant_view(request, concept_id):
    concept = concept_for(request.user, concept_id)
    locked = assistant.lock_reason(request)
    question = ""
    if request.method == "POST" and not locked:
        question = request.POST.get("question", "").strip()[:2000]
        if question:
            try:
                assistant.ask(request.user, concept, question)
                return redirect(request.path + "#latest")
            except assistant.AssistantError as error:
                messages.error(request, str(error))
    return render(
        request,
        "courses/assistant.html",
        {
            "concept": concept,
            "locked": locked,
            "question": question,
            "exchanges": request.user.assistant_exchanges.filter(concept=concept),
            "flagged": analytics.recurring_misconceptions(request.user, concept),
        },
    )


def stars_from(request):
    stars = request.POST.get("stars", "")
    return int(stars) if stars in ("1", "2", "3", "4", "5") else None


@student_only
@require_POST
def rate_answer(request, exchange_id):
    exchange = get_object_or_404(AssistantExchange, pk=exchange_id, student=request.user)
    if stars := stars_from(request):
        exchange.stars, exchange.comment = stars, request.POST.get("comment", "").strip()[:255]
        exchange.save(update_fields=["stars", "comment"])
        messages.success(request, "Rating saved")
    return redirect("courses:assistant", exchange.concept_id)


@student_only
@require_POST
def rate_intervention(request, intervention_id):
    intervention = get_object_or_404(
        Intervention.objects.filter(Q(student=None) | Q(student=request.user)), pk=intervention_id
    )
    concept_for(request.user, intervention.concept_id)
    if stars := stars_from(request):
        InterventionRating.objects.update_or_create(
            intervention=intervention,
            student=request.user,
            defaults={"stars": stars, "comment": request.POST.get("comment", "").strip()[:255]},
        )
        messages.success(request, "Rating saved")
    return redirect("courses:student_concept_detail", intervention.concept_id)


@student_only
def record(request):
    subject = current_subject(request)
    return render(request, "courses/record.html", record_context(request.user, subject) if subject else {})


def record_context(student, subject):
    scores = analytics.student_scores(student, subject.concepts.all())
    return {
        "subject": subject,
        "student": student,
        "record": analytics.subject_record(student, subject),
        "attendance": analytics.attendance_rate(student, subject),
        "map": analytics.progress_map(subject, scores),
        "exam_attempts": student.exam_attempts.filter(exam__subject=subject, submitted_at__isnull=False).select_related(
            "exam"
        ),
        "submissions": student.submissions.filter(assignment__subject=subject).select_related("assignment"),
    }
