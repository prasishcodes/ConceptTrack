from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from .models import Concept, ConceptPrerequisite, Enrolment, LectureMaterial, Subject


def home_view(request):
    subjects = Subject.objects.select_related("teacher").all()
    concepts = Concept.objects.select_related("subject").order_by("id")
    return render(
        request,
        "courses/home.html",
        {
            "subjects": subjects,
            "concepts": concepts,
        },
    )


@login_required
def dashboard_view(request):
    role = getattr(request.user, "role", "student")

    if role == "teacher":
        subjects = Subject.objects.filter(teacher=request.user)
        concepts = Concept.objects.filter(subject__in=subjects).select_related("subject")
        return render(
            request,
            "courses/teacher_dashboard.html",
            {"subjects": subjects, "concepts": concepts},
        )

    if role == "admin":
        subjects = Subject.objects.all()
        concepts = Concept.objects.select_related("subject").all()
        return render(
            request,
            "courses/admin_dashboard.html",
            {"subjects": subjects, "concepts": concepts},
        )

    enrolments = Enrolment.objects.filter(student=request.user).select_related("subject", "group")
    subject_ids = enrolments.values_list("subject_id", flat=True)
    concepts = (
        Concept.objects.filter(subject_id__in=subject_ids)
        .prefetch_related("prerequisites")
        .order_by("id")
    )
    prerequisites = ConceptPrerequisite.objects.filter(concept__in=concepts).select_related(
        "concept", "requires"
    )
    slides = LectureMaterial.objects.filter(concept__in=concepts)

    return render(
        request,
        "courses/student_dashboard.html",
        {
            "enrolments": enrolments,
            "concepts": concepts,
            "prerequisites": prerequisites,
            "slides": slides,
        },
    )


@login_required
def student_concept_detail(request, concept_id):
    from django.shortcuts import get_object_or_404
    from .models import (
        AnswerOption,
        ConceptScoreSnapshot,
        ConfusionFlag,
        DifficultyLevel,
        Question,
        QuizAnswer,
        QuizAttempt,
        TrendLabel,
    )

    concept = get_object_or_404(
        Concept.objects.select_related("subject").prefetch_related("prerequisites"),
        pk=concept_id,
    )

    prereqs = ConceptPrerequisite.objects.filter(concept=concept).select_related("requires")
    prereq_items = []
    for link in prereqs:
        req_concept = link.requires
        snap = (
            ConceptScoreSnapshot.objects.filter(student=request.user, concept=req_concept)
            .order_by("-recorded_at")
            .first()
        )
        req_score = snap.score if snap else 0.0
        prereq_items.append(
            {
                "concept": req_concept,
                "score": req_score,
                "at_risk": req_score < 60.0,
            }
        )

    latest_snap = (
        ConceptScoreSnapshot.objects.filter(student=request.user, concept=concept)
        .order_by("-recorded_at")
        .first()
    )
    latest_score = latest_snap.score if latest_snap else 0.0
    recommended_difficulty = (
        latest_snap.recommended_difficulty if latest_snap else DifficultyLevel.EASY
    )

    valid_difficulties = {choice[0] for choice in DifficultyLevel.choices}
    selected_difficulty = request.GET.get("difficulty", recommended_difficulty)
    if selected_difficulty not in valid_difficulties:
        selected_difficulty = DifficultyLevel.EASY

    flag_saved = False
    quiz_result = None

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "flag_confusion":
            note = request.POST.get("note", "").strip()
            ConfusionFlag.objects.create(
                student=request.user,
                concept=concept,
                note=note,
                resolved=False,
            )
            flag_saved = True

        elif action == "submit_quiz":
            posted_diff = request.POST.get("difficulty", selected_difficulty)
            if posted_diff not in valid_difficulties:
                posted_diff = DifficultyLevel.EASY
            selected_difficulty = posted_diff

            questions_qs = Question.objects.filter(
                concept=concept, difficulty=selected_difficulty
            ).prefetch_related("options__misconception")

            total_count = questions_qs.count()
            correct_count = 0
            details = []
            detected_map = {}

            attempt = QuizAttempt.objects.create(
                student=request.user,
                concept=concept,
                difficulty=selected_difficulty,
                score=0.0,
            )

            for q in questions_qs:
                picked_id = request.POST.get(f"question_{q.id}")
                selected_opt = q.options.filter(pk=picked_id).first() if picked_id else None
                correct_opt = next((o for o in q.options.all() if o.is_correct), None)
                is_correct = bool(selected_opt and selected_opt.is_correct)

                if is_correct:
                    correct_count += 1
                elif selected_opt and selected_opt.misconception:
                    m = selected_opt.misconception
                    detected_map[m.id] = m

                QuizAnswer.objects.create(
                    attempt=attempt,
                    question=q,
                    selected_option=selected_opt,
                    is_correct=is_correct,
                )
                details.append(
                    {
                        "question": q,
                        "selected": selected_opt,
                        "correct_option": correct_opt,
                        "is_correct": is_correct,
                    }
                )

            score_pct = round((correct_count / total_count) * 100.0, 1) if total_count else 0.0
            attempt.score = score_pct
            attempt.save(update_fields=["score"])

            if score_pct >= 80.0:
                next_diff = DifficultyLevel.HARD
            elif score_pct >= 50.0:
                next_diff = DifficultyLevel.MEDIUM
            else:
                next_diff = DifficultyLevel.EASY

            if latest_snap is None:
                trend = TrendLabel.STABLE
            elif score_pct > latest_snap.score + 2.0:
                trend = TrendLabel.IMPROVING
            elif score_pct < latest_snap.score - 2.0:
                trend = TrendLabel.DECLINING
            else:
                trend = TrendLabel.STABLE

            new_snap = ConceptScoreSnapshot.objects.create(
                student=request.user,
                concept=concept,
                score=score_pct,
                recommended_difficulty=next_diff,
                trend=trend,
            )
            latest_score = new_snap.score
            recommended_difficulty = new_snap.recommended_difficulty

            quiz_result = {
                "score": score_pct,
                "correct_count": correct_count,
                "total_count": total_count,
                "details": details,
                "detected_misconceptions": list(detected_map.values()),
            }

    questions = Question.objects.filter(
        concept=concept, difficulty=selected_difficulty
    ).prefetch_related("options__misconception")

    return render(
        request,
        "courses/student_concept_detail.html",
        {
            "concept": concept,
            "prereq_items": prereq_items,
            "latest_score": latest_score,
            "recommended_difficulty": recommended_difficulty,
            "difficulty_choices": DifficultyLevel.choices,
            "selected_difficulty": selected_difficulty,
            "questions": questions,
            "quiz_result": quiz_result,
            "flag_saved": flag_saved,
        },
    )


@login_required
def teacher_confusion_map(request):
    from django.db.models import Avg, Count
    from django.shortcuts import get_object_or_404
    from .models import (
        ConceptScoreSnapshot,
        ConfusionFlag,
        ImprovementRecord,
        Intervention,
        QuizAnswer,
    )

    subjects = Subject.objects.all()
    if getattr(request.user, "role", "") == "teacher":
        subjects = subjects.filter(teacher=request.user)

    message = None
    if request.method == "POST":
        concept_id = request.POST.get("concept_id")
        intervention_type = request.POST.get("intervention_type", "Clarification & Follow-Up").strip()
        notes = request.POST.get("clarification_notes", "").strip()
        resolve_flags = bool(request.POST.get("resolve_flags"))

        concept = get_object_or_404(Concept, pk=concept_id)
        Intervention.objects.create(
            concept=concept,
            teacher=request.user,
            intervention_type=intervention_type or "Clarification & Follow-Up",
            clarification_notes=notes,
        )
        if resolve_flags:
            ConfusionFlag.objects.filter(concept=concept, resolved=False).update(resolved=True)
        message = f"Saved intervention for {concept.name}."

    concepts = Concept.objects.filter(subject__in=subjects).select_related("subject").order_by("order", "id")
    concept_rows = []
    for concept in concepts:
        open_flags = ConfusionFlag.objects.filter(concept=concept, resolved=False).count()
        avg_score = ConceptScoreSnapshot.objects.filter(concept=concept).aggregate(avg=Avg("score"))["avg"]
        top_misc = (
            QuizAnswer.objects.filter(
                attempt__concept=concept,
                is_correct=False,
                selected_option__misconception__isnull=False,
            )
            .values("selected_option__misconception__label")
            .annotate(total=Count("id"))
            .order_by("-total")
            .first()
        )
        concept_rows.append(
            {
                "concept": concept,
                "open_flags": open_flags,
                "avg_score": avg_score,
                "top_misconception": (
                    {"label": top_misc["selected_option__misconception__label"]} if top_misc else None
                ),
                "top_misconception_count": top_misc["total"] if top_misc else 0,
            }
        )

    concept_rows.sort(key=lambda r: (-r["open_flags"], r["avg_score"] if r["avg_score"] is not None else 101))

    improvements = (
        ImprovementRecord.objects.filter(intervention__concept__in=concepts)
        .select_related("intervention__concept", "student")
        .order_by("-measured_at")
    )

    return render(
        request,
        "courses/teacher_confusion_map.html",
        {
            "concept_rows": concept_rows,
            "improvements": improvements,
            "message": message,
        },
    )
