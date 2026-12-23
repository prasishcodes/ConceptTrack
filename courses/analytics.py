"""Concept scoring, the Confusion Index, misconception detection, difficulty steps and
before/after measurement. Everything here is rule-based and uses no external service."""
from collections import Counter, defaultdict

from django.db import transaction
from django.utils import timezone

from .models import (
    ConceptPrerequisite,
    ConceptScoreSnapshot,
    ConfusionFlag,
    DifficultyLevel,
    ImprovementRecord,
    Intervention,
    QuizAnswer,
    QuizAttempt,
    TrendLabel,
)

LEVELS = [DifficultyLevel.EASY, DifficultyLevel.MEDIUM, DifficultyLevel.HARD]

RECENT_ANSWERS = 6  # answers per student and concept that count as current understanding
STREAK_TO_RISE = 3  # consecutive correct answers at a level before the next one is recommended
RECURRING = 2  # times a student picks the same misconception before it is flagged
CLASS_SHARE = 0.25  # share of answering students that makes a misconception a class-wide one
TREND_MARGIN = 5  # points away from the recent average before a trend is called

WEIGHT_ERRORS, WEIGHT_STUDENTS, WEIGHT_FLAGS = 0.60, 0.25, 0.15
RELIABILITY = 5  # answers at which the observed error rate and the neutral prior weigh the same


def band(understanding):
    """Confusion band for an understanding percentage: 0-40 high, 41-60 moderate, 61-100 low."""
    if understanding is None:
        return "none"
    return "high" if understanding <= 40 else "moderate" if understanding <= 60 else "low"


def confusion_index(wrong, answers, struggling_share, flagged_share):
    """0 (clear) to 100 (confused).

    A few answers say little, so the error rate is pulled towards 50% until enough exist."""
    error = (wrong + 0.5 * RELIABILITY) / (answers + RELIABILITY)
    return round(100 * (WEIGHT_ERRORS * error + WEIGHT_STUDENTS * struggling_share + WEIGHT_FLAGS * flagged_share), 1)


def latest_snapshots(concepts, **filters):
    """{(student_id, concept_id): newest snapshot}"""
    rows = ConceptScoreSnapshot.objects.filter(concept__in=concepts, **filters).order_by("recorded_at", "id")
    return {(s.student_id, s.concept_id): s for s in rows}


def student_scores(student, concepts):
    return {concept_id: s.score for (_, concept_id), s in latest_snapshots(concepts, student=student).items()}


def class_scores(subject):
    """Average of each enrolled student's latest score, per concept."""
    scores = defaultdict(list)
    enrolled = subject.enrolments.values("student")
    for (_, concept_id), s in latest_snapshots(subject.concepts.all(), student__in=enrolled).items():
        scores[concept_id].append(s.score)
    return {concept_id: sum(v) / len(v) for concept_id, v in scores.items()}


def recent_answers(subject, **filters):
    """{(concept_id, student_id): newest answers first}, enrolled students only."""
    # shortcut: loads the subject's whole answer history, move the cut-off into SQL beyond a few classes
    rows = (
        QuizAnswer.objects.filter(
            attempt__concept__subject=subject, attempt__student__enrolments__subject=subject, **filters
        )
        .select_related("attempt", "selected_option__misconception")
        .order_by("-attempt__submitted_at", "-id")
    )
    grouped = defaultdict(list)
    for answer in rows:
        bucket = grouped[answer.attempt.concept_id, answer.attempt.student_id]
        if len(bucket) < RECENT_ANSWERS:
            bucket.append(answer)
    return grouped


def misconceptions_in(answers):
    return Counter(
        a.selected_option.misconception for a in answers if a.selected_option and a.selected_option.misconception
    )


def recurring_misconceptions(student, concept):
    answers = recent_answers(concept.subject, attempt__student=student, attempt__concept=concept)
    found = misconceptions_in(answers[concept.pk, student.pk])
    return [(m, n) for m, n in found.most_common() if n >= RECURRING]


def confusion_map(subject):
    """One row per concept, most confusing first. Concepts without evidence come last."""
    enrolled = subject.enrolments.count()
    averages = class_scores(subject)
    flags = defaultdict(set)
    for concept_id, student_id in ConfusionFlag.objects.filter(
        concept__subject=subject, resolved=False, student__enrolments__subject=subject
    ).values_list("concept_id", "student_id"):
        flags[concept_id].add(student_id)

    by_concept = defaultdict(list)
    for (concept_id, _), answers in recent_answers(subject).items():
        by_concept[concept_id].append(answers)

    rows = []
    for concept in subject.concepts.all():
        groups = by_concept[concept.pk]
        total = sum(len(g) for g in groups)
        wrong = sum(not a.is_correct for g in groups for a in g)
        picked, holders, struggling = Counter(), Counter(), 0
        for group in groups:
            misses = sum(not a.is_correct for a in group)
            struggling += 1 if misses > 1 else 0.5 * misses  # one slip counts half, a repeated error in full
            found = misconceptions_in(group)
            picked.update(found)
            holders.update(found.keys())
        flagged = len(flags[concept.pk])
        index = None
        if total or flagged:
            index = confusion_index(
                wrong, total, struggling / len(groups) if groups else 0, flagged / enrolled if enrolled else 0
            )
        rows.append(
            {
                "concept": concept,
                "index": index,
                "band": band(None if index is None else 100 - index),
                "average": averages.get(concept.pk),
                "answers": total,
                "students": len(groups),
                "flags": flagged,
                "misconceptions": [
                    {
                        "misconception": m,
                        "count": count,
                        "students": holders[m],
                        "widespread": holders[m] >= 2 and holders[m] / len(groups) >= CLASS_SHARE,
                    }
                    for m, count in picked.most_common()
                ],
            }
        )
    rows.sort(key=lambda r: -1 if r["index"] is None else r["index"], reverse=True)
    return rows


def concept_index(concept):
    return next(r["index"] for r in confusion_map(concept.subject) if r["concept"] == concept)


def progress_map(subject, scores):
    """Concepts laid out by prerequisite depth, with everything downstream of a weak concept at risk."""
    concepts = list(subject.concepts.all())
    requires = defaultdict(list)
    for concept_id, required_id in ConceptPrerequisite.objects.filter(
        concept__subject=subject, requires__subject=subject
    ).values_list("concept_id", "requires_id"):
        requires[concept_id].append(required_id)

    def ancestors(pk):
        seen, queue = set(), list(requires[pk])
        while queue:
            current = queue.pop()
            if current not in seen:
                seen.add(current)
                queue += requires[current]
        return seen - {pk}

    above = {c.pk: ancestors(c.pk) for c in concepts}
    names = {c.pk: c.name for c in concepts}
    depth = {}
    for pk in sorted(above, key=lambda pk: len(above[pk])):
        depth[pk] = max((depth.get(r, -1) for r in requires[pk]), default=-1) + 1

    width, height, gap_x, gap_y = 208, 112, 56, 24
    used, nodes, position = Counter(), [], {}
    for concept in concepts:
        column = depth[concept.pk]
        x, y = column * (width + gap_x), used[column] * (height + gap_y)
        used[column] += 1
        position[concept.pk] = (x, y)
        score = scores.get(concept.pk)
        weak = [names[r] for r in above[concept.pk] if band(scores.get(r)) in ("high", "moderate")]
        nodes.append({"concept": concept, "score": score, "band": band(score), "x": x, "y": y, "at_risk": weak})
    lines = []
    for concept_id, required in requires.items():
        for r in required:
            (x1, y1), (x2, y2) = position[r], position[concept_id]
            start, end, mid = x1 + width, x2, (x1 + width + x2) / 2
            y1, y2 = y1 + height / 2, y2 + height / 2
            lines.append(f"M{start} {y1} C{mid} {y1} {mid} {y2} {end - 6} {y2}")
    return {
        "nodes": nodes,
        "lines": lines,
        "width": (max(used, default=0) + 1) * (width + gap_x) - gap_x,
        "height": max(used.values(), default=1) * (height + gap_y) - gap_y,
    }


def recommended_level(student, concept):
    snapshot = ConceptScoreSnapshot.objects.filter(student=student, concept=concept).first()
    return snapshot.recommended_difficulty if snapshot else DifficultyLevel.EASY


def next_level(student, concept, current, attempt):
    """Step up after a streak at the current level, step back on a recurring misconception."""
    if attempt.difficulty != current:
        return current
    place = LEVELS.index(current)
    recurring = {m.pk for m, _ in recurring_misconceptions(student, concept)}
    if attempt.answers.filter(selected_option__misconception__in=recurring).exists():
        return LEVELS[max(place - 1, 0)]
    streak = list(
        QuizAnswer.objects.filter(
            attempt__student=student,
            attempt__concept=concept,
            attempt__difficulty=current,
            attempt__exam_attempt=None,
            attempt__is_post_intervention=False,
        )
        .order_by("-attempt__submitted_at", "-id")
        .values_list("is_correct", flat=True)[:STREAK_TO_RISE]
    )
    if len(streak) == STREAK_TO_RISE and all(streak):
        return LEVELS[min(place + 1, len(LEVELS) - 1)]
    return current


def trend_for(score, previous):
    if not previous:
        return TrendLabel.STABLE
    change = score - sum(previous) / len(previous)
    if abs(change) <= TREND_MARGIN:
        return TrendLabel.STABLE
    return TrendLabel.IMPROVING if change > 0 else TrendLabel.DECLINING


@transaction.atomic
def record_attempt(student, concept, questions, picks, difficulty, *, followup=None, exam_attempt=None, at=None):
    """Mark one concept's answers and store the score. picks maps question id to the chosen option id."""
    at = at or timezone.now()
    marked = []
    for question in questions:
        options = {str(o.pk): o for o in question.options.all()}
        chosen = options.get(str(picks.get(question.pk)))  # an option of another question counts as unanswered
        marked.append((question, chosen, bool(chosen and chosen.is_correct)))
    score = round(100 * sum(ok for *_, ok in marked) / len(marked), 1)

    current = recommended_level(student, concept)
    previous = ConceptScoreSnapshot.objects.filter(student=student, concept=concept)
    trend = trend_for(score, list(previous.values_list("score", flat=True)[:3]))
    attempt = QuizAttempt.objects.create(
        student=student,
        concept=concept,
        difficulty=difficulty,
        score=score,
        is_post_intervention=followup is not None,
        exam_attempt=exam_attempt,
        submitted_at=at,
    )
    QuizAnswer.objects.bulk_create(
        QuizAnswer(attempt=attempt, question=q, selected_option=o, is_correct=ok) for q, o, ok in marked
    )
    if followup is None and exam_attempt is None:
        current = next_level(student, concept, current, attempt)
    if followup is not None:
        ImprovementRecord.objects.create(
            intervention=followup,
            student=student,
            before_score=baseline_score(followup, student),
            after_score=score,
            measured_at=at,
        )
    ConceptScoreSnapshot.objects.create(
        student=student, concept=concept, score=score, recommended_difficulty=current, trend=trend, recorded_at=at
    )
    return attempt


def baseline_score(intervention, student):
    """The student's last score on the concept before the intervention, or None."""
    return (
        ConceptScoreSnapshot.objects.filter(
            student=student, concept=intervention.concept, recorded_at__lt=intervention.created_at
        )
        .values_list("score", flat=True)
        .first()
    )


def pending_followups(student):
    """Open follow-up quizzes the student can take. Without a score from before there is nothing to compare."""
    open_ones = (
        Intervention.objects.filter(followup_open=True, concept__subject__enrolments__student=student)
        .exclude(improvement_records__student=student)
        .select_related("concept__subject", "teacher")
    )
    return [i for i in open_ones if i.student_id in (None, student.pk) and baseline_score(i, student) is not None]


def history(concept, student=None):
    """Score points plus the misconceptions and interventions to mark on them. Class averages without a student."""
    snapshots = ConceptScoreSnapshot.objects.filter(
        concept=concept, student__enrolments__subject=concept.subject
    ).order_by("recorded_at", "id")
    interventions = Intervention.objects.filter(concept=concept).select_related("teacher", "student")
    if student:
        snapshots = snapshots.filter(student=student)
        points = [(s.recorded_at, s.score) for s in snapshots]
        interventions = [i for i in interventions if i.student_id in (None, student.pk)]
    else:
        latest, daily = {}, {}
        for s in snapshots:
            latest[s.student_id] = s.score
            daily[timezone.localdate(s.recorded_at)] = (s.recorded_at, sum(latest.values()) / len(latest))
        points = list(daily.values())

    events = [
        {"at": i.created_at, "kind": "Intervention", "text": i.intervention_type, "detail": i.clarification_notes}
        for i in interventions
        if student or i.student_id is None
    ]
    if student:
        seen = Counter()
        answers = (
            QuizAnswer.objects.filter(
                attempt__student=student, attempt__concept=concept, selected_option__misconception__isnull=False
            )
            .select_related("attempt", "selected_option__misconception")
            .order_by("attempt__submitted_at", "id")
        )
        for answer in answers:
            found = answer.selected_option.misconception
            seen[found.pk] += 1
            if seen[found.pk] == RECURRING:
                events.append(
                    {
                        "at": answer.attempt.submitted_at,
                        "kind": "Misconception flagged",
                        "text": found.label,
                        "detail": found.description,
                    }
                )
    events.sort(key=lambda e: e["at"], reverse=True)
    return {"points": points, "events": events}


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def subject_record(student, subject):
    """Quiz mastery, exams and assignments side by side. The overall figure is their plain average."""
    concepts = mean(student_scores(student, subject.concepts.all()).values())
    exams = mean(student.exam_attempts.filter(exam__subject=subject).values_list("score", flat=True))
    submissions = student.submissions.filter(assignment__subject=subject).select_related("assignment")
    assignments = mean(s.percent for s in submissions)
    return {
        "concepts": concepts,
        "exams": exams,
        "assignments": assignments,
        "overall": mean([concepts, exams, assignments]),
    }


def attendance_rate(student, subject):
    days = list(student.attendance.filter(subject=subject).values_list("present", flat=True))
    return 100 * sum(days) / len(days) if days else None


def effects_report(subject, start, end):
    """Interventions between two dates, their measured change, and how untouched concepts moved meanwhile."""
    enrolled = set(subject.enrolments.values_list("student_id", flat=True))
    interventions = (
        Intervention.objects.filter(concept__subject=subject, created_at__date__range=(start, end))
        .select_related("concept")
        .prefetch_related("improvement_records", "ratings")
    )
    per_concept = defaultdict(list)
    for intervention in interventions:
        per_concept[intervention.concept].append(intervention)

    change = defaultdict(list)
    first_last = {}
    for concept_id, student_id, score in (
        ConceptScoreSnapshot.objects.filter(
            concept__subject=subject, student__in=enrolled, recorded_at__date__range=(start, end)
        )
        .order_by("recorded_at", "id")
        .values_list("concept_id", "student_id", "score")
    ):
        first, _, n = first_last.get((concept_id, student_id), (score, score, 0))
        first_last[concept_id, student_id] = (first, score, n + 1)
    for (concept_id, _), (first, last, n) in first_last.items():
        if n > 1:
            change[concept_id].append(last - first)

    rows, untouched = [], []
    for concept in subject.concepts.all():
        moved = mean(change[concept.pk])
        items = per_concept.get(concept)
        if not items:
            untouched.append({"concept": concept, "change": moved})
            continue
        records = [r for i in items for r in i.improvement_records.all()]
        involved = set()
        for i in items:
            involved |= {i.student_id} if i.student_id else enrolled
        before, after = mean(r.before_score for r in records), mean(r.after_score for r in records)
        rows.append(
            {
                "concept": concept,
                "types": Counter(i.intervention_type for i in items).most_common(),
                "involved": len(involved),
                "measured": len({r.student_id for r in records}),
                "before": before,
                "after": after,
                "gain": after - before if records else None,
                "improved": 100 * sum(r.after_score > r.before_score for r in records) / len(records)
                if records
                else None,
                "rating": mean(r.stars for i in items for r in i.ratings.all()),
                "index_before": mean(i.index_before for i in items),
                "change": moved,
            }
        )
    rows.sort(key=lambda r: r["gain"] if r["gain"] is not None else -101, reverse=True)
    return {
        "rows": rows,
        "untouched": untouched,
        "touched_change": mean(r["change"] for r in rows),
        "untouched_change": mean(u["change"] for u in untouched),
    }
