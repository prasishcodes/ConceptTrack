"""What teachers and administrators do: confusion map, interventions, reports, marking and content."""
import csv
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from . import analytics, forms
from .access import concept_for, current_subject, staff_only, subjects_for
from .models import (
    AssistantExchange,
    AttendanceRecord,
    ConfusionFlag,
    Exam,
    ImprovementRecord,
    Intervention,
    SlidePromptLog,
    Submission,
)
from .views_student import record_context

User = get_user_model()


@staff_only
def confusion_map(request):
    subject = current_subject(request)
    if subject is None:
        return render(request, "courses/teacher_confusion_map.html", {})
    form = forms.InterventionForm(
        request.POST or None, subject=subject, initial={"concept": request.GET.get("concept")}
    )
    if request.method == "POST" and form.is_valid():
        intervention = form.save(commit=False)
        intervention.teacher = request.user
        intervention.index_before = analytics.concept_index(intervention.concept)
        with transaction.atomic():
            if intervention.followup_open:
                # one open follow-up per concept and audience, so a score change belongs to one intervention
                Intervention.objects.filter(
                    concept=intervention.concept, student=intervention.student, followup_open=True
                ).update(followup_open=False)
            intervention.save()
            if form.cleaned_data["resolve_flags"]:
                flags = ConfusionFlag.objects.filter(concept=intervention.concept, resolved=False)
                if intervention.student:
                    flags = flags.filter(student=intervention.student)
                flags.update(resolved=True)
        messages.success(request, f"Intervention saved for {intervention.concept.name}")
        return redirect(f"{request.path}?subject={subject.pk}")
    rows = analytics.confusion_map(subject)
    improvements = (
        ImprovementRecord.objects.filter(intervention__concept__subject=subject)
        .select_related("intervention__concept", "student")
        .order_by("-measured_at")[:12]
    )
    scored = [r for r in rows if r["index"] is not None]
    return render(
        request,
        "courses/teacher_confusion_map.html",
        {
            "subject": subject,
            "rows": rows,
            "form": form,
            "improvements": improvements,
            "chart": {
                "labels": [r["concept"].name for r in scored],
                "values": [r["index"] for r in scored],
                "bands": [r["band"] for r in scored],
            },
        },
    )


@staff_only
def concept_report(request, concept_id):
    concept = concept_for(request.user, concept_id)
    row = next(r for r in analytics.confusion_map(concept.subject) if r["concept"] == concept)
    snapshots = analytics.latest_snapshots([concept])
    students = User.objects.filter(enrolments__subject=concept.subject).order_by("first_name", "username")
    prompts = dict(
        SlidePromptLog.objects.filter(concept=concept).values_list("action").annotate(n=Count("pk")).order_by()
    )
    return render(
        request,
        "courses/concept_report.html",
        {
            "concept": concept,
            "subject": concept.subject,
            "row": row,
            "students": [
                {
                    "student": s,
                    "snapshot": snapshots.get((s.pk, concept.pk)),
                    "band": analytics.band(getattr(snapshots.get((s.pk, concept.pk)), "score", None)),
                }
                for s in students
            ],
            "flags": concept.confusion_flags.filter(resolved=False).select_related("student"),
            "prompts": prompts,
            "questions": concept.assistant_exchanges.select_related("student").order_by("-asked_at")[:10],
        },
    )


@staff_only
def students(request):
    subject = current_subject(request)
    rows = []
    if subject:
        for e in subject.enrolments.select_related("student", "group").order_by("student__first_name"):
            rows.append(
                {
                    "enrolment": e,
                    "record": analytics.subject_record(e.student, subject),
                    "attendance": analytics.attendance_rate(e.student, subject),
                }
            )
    return render(request, "courses/students.html", {"subject": subject, "rows": rows})


@staff_only
def student_record(request, subject_id, student_id):
    subject = get_object_or_404(subjects_for(request.user), pk=subject_id)
    student = get_object_or_404(User.objects.filter(enrolments__subject=subject), pk=student_id)
    return render(request, "courses/record.html", record_context(student, subject))


@staff_only
def attendance(request):
    subject = current_subject(request)
    date = parse_date(request.GET.get("date", "")) or timezone.localdate()
    enrolled = subject.enrolments.select_related("student").order_by("student__first_name") if subject else []
    if request.method == "POST" and subject:
        present = set(request.POST.getlist("present"))
        with transaction.atomic():
            for e in enrolled:
                AttendanceRecord.objects.update_or_create(
                    subject=subject, student=e.student, date=date, defaults={"present": str(e.student_id) in present}
                )
        messages.success(request, f"Attendance saved for {date:%d %b %Y}")
        return redirect(f"{request.path}?subject={subject.pk}&date={date}")
    saved = dict(AttendanceRecord.objects.filter(subject=subject, date=date).values_list("student_id", "present"))
    return render(
        request,
        "courses/attendance.html",
        {
            "subject": subject,
            "date": date,
            "rows": [{"student": e.student, "present": saved.get(e.student_id, True)} for e in enrolled],
            "saved": bool(saved),
        },
    )


# Marking


@staff_only
def grade_assignment(request, pk):
    subjects = subjects_for(request.user)
    assignment = get_object_or_404(forms.Assignment.objects.filter(subject__in=subjects), pk=pk)
    submissions = list(assignment.submissions.select_related("student").order_by("student__first_name"))
    posted = request.POST.get("submission", "")
    if request.method == "POST":
        submission = get_object_or_404(Submission, pk=posted if posted.isdigit() else 0, assignment=assignment)
        form = forms.GradeForm(request.POST, instance=submission, prefix=f"s{submission.pk}")
        if form.is_valid():
            form.save()
            messages.success(request, f"Marks saved for {submission.student}")
            return redirect("courses:grade_assignment", assignment.pk)
    rows = [
        {
            "submission": s,
            "form": form
            if request.method == "POST" and str(s.pk) == posted
            else forms.GradeForm(instance=s, prefix=f"s{s.pk}"),
        }
        for s in submissions
    ]
    missing = User.objects.filter(enrolments__subject=assignment.subject).exclude(submissions__assignment=assignment)
    return render(
        request,
        "courses/grade_assignment.html",
        {"assignment": assignment, "subject": assignment.subject, "rows": rows, "missing": missing},
    )


@staff_only
def exam_overview(request, pk):
    exam = get_object_or_404(Exam.objects.filter(subject__in=subjects_for(request.user)), pk=pk)
    attempts = exam.attempts.select_related("student", "exam").order_by("-score")
    concepts = (
        exam.subject.concepts.filter(quiz_attempts__exam_attempt__exam=exam)
        .annotate(average=Avg("quiz_attempts__score"))
        .order_by("average")
    )
    return render(
        request,
        "courses/exam_overview.html",
        {
            "exam": exam,
            "subject": exam.subject,
            "attempts": attempts,
            "average": analytics.mean(a.score for a in attempts),
            "concepts": [{"concept": c, "score": c.average, "band": analytics.band(c.average)} for c in concepts],
        },
    )


# Effects report


@staff_only
def effects_report(request):
    subject = current_subject(request)
    end = parse_date(request.GET.get("end", "")) or timezone.localdate()
    start = parse_date(request.GET.get("start", "")) or end - timedelta(days=90)
    if subject is None:
        return render(request, "courses/effects_report.html", {})
    report = analytics.effects_report(subject, start, end)
    if request.GET.get("format") == "csv":
        return report_csv(subject, start, end, report)
    asked = AssistantExchange.objects.filter(concept__subject=subject, asked_at__date__range=(start, end))
    return render(
        request,
        "courses/effects_report.html",
        {
            "subject": subject,
            "start": start,
            "end": end,
            "report": report,
            "simulated": subject.enrolments.filter(student__is_simulated=True).count(),
            "assistant": asked.values("concept__name")
            .annotate(questions=Count("pk"), rated=Count("stars"), rating=Avg("stars"))
            .order_by("-questions"),
            "low_rated": asked.filter(stars__lte=2).select_related("concept").order_by("stars", "-asked_at")[:10],
            "chart": {
                "labels": [r["concept"].name for r in report["rows"] if r["measured"]],
                "before": [round(r["before"], 1) for r in report["rows"] if r["measured"]],
                "after": [round(r["after"], 1) for r in report["rows"] if r["measured"]],
            },
        },
    )


def report_csv(subject, start, end, report):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="effects-report-{start}-to-{end}.csv"'

    def cell(value):
        if isinstance(value, float):
            return round(value, 1)
        # a leading formula character would run when the file is opened in a spreadsheet
        return f"'{value}" if isinstance(value, str) and value[:1] in "=+-@" and value else value

    writer = csv.writer(response)
    writer.writerow(
        ["Concept", "Interventions", "Students involved", "Students measured", "Before %", "After %", "Change"]
        + ["Improved %", "Rating (1-5)", "Confusion Index before"]
    )
    for r in report["rows"]:
        kinds = "; ".join(f"{name} x{n}" for name, n in r["types"])
        keys = ["involved", "measured", "before", "after", "gain", "improved", "rating", "index_before"]
        writer.writerow([cell(r["concept"].name), cell(kinds)] + [cell(r[k]) for k in keys])
    for u in report["untouched"]:
        writer.writerow([cell(u["concept"].name), "none", 0, 0, "", "", cell(u["change"]), "", "", ""])
    return response


# Content management: one list and one form page for every kind of record

# kind: (form, path from the model to its subject or None, columns, administrators only)
KINDS = {
    "concepts": (
        forms.ConceptForm,
        "subject",
        [
            ("Name", "name"),
            ("Order", "order"),
            ("Requires", lambda c: ", ".join(p.name for p in c.prerequisites.all())),
            ("Major topic", lambda c: "Yes" if c.is_major else ""),
        ],
        False,
    ),
    "materials": (
        forms.MaterialForm,
        "concept__subject",
        [("Title", "title"), ("Concept", "concept"), ("Type", lambda m: "Video" if m.is_video else "Slides")],
        False,
    ),
    "misconceptions": (
        forms.MisconceptionForm,
        "concept__subject",
        [("Misconception", "label"), ("Concept", "concept")],
        False,
    ),
    "questions": (
        forms.QuestionForm,
        "concept__subject",
        [
            ("Question", "prompt"),
            ("Concept", "concept"),
            ("Level", lambda q: q.get_difficulty_display()),
            ("Used in", lambda q: "Exam bank" if q.is_exam_bank else "Follow-up" if q.is_followup else "Practice"),
        ],
        False,
    ),
    "announcements": (forms.AnnouncementForm, "subject", [("Title", "title"), ("Posted", "created_at")], False),
    "assignments": (
        forms.AssignmentForm,
        "subject",
        [("Title", "title"), ("Due", "due_at"), ("Submissions", lambda a: a.submissions.count())],
        False,
    ),
    "exams": (
        forms.ExamForm,
        "subject",
        [("Title", "title"), ("Opens", "opens_at"), ("Closes", "closes_at"), ("Taken", lambda e: e.attempts.count())],
        False,
    ),
    "subjects": (forms.SubjectAdminForm, None, [("Name", "name"), ("Code", "code"), ("Teacher", "teacher")], True),
    "groups": (
        forms.GroupForm,
        "subject",
        [("Group", "name"), ("Mentor", "mentor"), ("Students", lambda g: g.enrolments.count())],
        True,
    ),
    "enrolments": (forms.EnrolmentForm, "subject", [("Student", "student"), ("Group", "group")], True),
    "guardians": (forms.GuardianForm, None, [("Guardian", "guardian"), ("Student", "student")], True),
}
REVIEW_PAGES = {"assignments": "courses:grade_assignment", "exams": "courses:exam_overview"}


def manage_scope(request, kind):
    """The form, records and subject behind a management page, limited to what this user may edit."""
    if kind not in KINDS:
        raise Http404
    form_class, path, columns, admin_only = KINDS[kind]
    if admin_only and request.user.role != "admin":
        raise Http404
    records = form_class._meta.model.objects.all()
    if path is None:
        return form_class, records, columns, None
    subject = current_subject(request, manage=True)
    return form_class, records.filter(**{path: subject}) if subject else records.none(), columns, subject


def manage_url(kind, subject):
    return reverse("courses:manage", args=[kind]) + (f"?subject={subject.pk}" if subject else "")


@staff_only
def manage(request, kind):
    form_class, records, columns, subject = manage_scope(request, kind)
    related = [f.name for f in records.model._meta.fields if f.many_to_one]
    rows = []
    for item in records.select_related(*related) if related else records:
        cells = [column(item) if callable(column) else getattr(item, column) for _, column in columns]
        review = reverse(REVIEW_PAGES[kind], args=[item.pk]) if kind in REVIEW_PAGES else ""
        rows.append({"pk": item.pk, "cells": cells, "review": review})
    return render(
        request,
        "courses/manage_list.html",
        {
            "kind": kind,
            "name": form_class._meta.model._meta.verbose_name,
            "headings": [heading for heading, _ in columns],
            "rows": rows,
            "subject": subject,
            "needs_subject": KINDS[kind][1] is not None,
        },
    )


@staff_only
def manage_edit(request, kind, pk=None):
    form_class, records, _, subject = manage_scope(request, kind)
    if KINDS[kind][1] and subject is None:
        raise Http404
    instance = get_object_or_404(records, pk=pk) if pk else None
    form = form_class(request.POST or None, request.FILES or None, instance=instance, subject=subject)
    options = None
    if kind == "questions":
        options = forms.OptionFormSet(request.POST or None, instance=form.instance, subject=subject)
    # both are checked, so every error shows at once
    if request.method == "POST" and all([form.is_valid(), options is None or options.is_valid()]):
        with transaction.atomic():
            if kind == "announcements" and not pk:
                form.instance.author = request.user
            form.save()
            if options is not None:
                options.save()
        messages.success(request, f"Saved {form.instance}")
        return redirect(manage_url(kind, subject))
    return render(
        request,
        "courses/manage_form.html",
        {
            "kind": kind,
            "name": form_class._meta.model._meta.verbose_name,
            "form": form,
            "options": options,
            "subject": subject,
            "instance": instance,
            "back": manage_url(kind, subject),
        },
    )


@staff_only
@require_POST
def manage_delete(request, kind, pk):
    _, records, _, subject = manage_scope(request, kind)
    item = get_object_or_404(records, pk=pk)
    label = str(item)
    item.delete()
    messages.success(request, f"Deleted {label}")
    return redirect(manage_url(kind, subject))
