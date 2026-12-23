"""Pages shared by several roles: landing, dashboards, files, history, messages and appointments."""
import mimetypes
import re

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from . import analytics
from .access import concept_for, current_subject, role_required, subjects_for, tutor_for
from .forms import AppointmentForm, MessageForm
from .models import (
    Announcement,
    Appointment,
    Concept,
    ConfusionFlag,
    Intervention,
    LectureMaterial,
    Message,
    Subject,
    Submission,
)

User = get_user_model()


def home_view(request):
    return render(
        request, "courses/home.html", {"subjects": Subject.objects.prefetch_related("concepts").order_by("name")}
    )


@login_required
def dashboard_view(request):
    return {
        "teacher": teacher_dashboard,
        "admin": admin_dashboard,
        "guardian": guardian_dashboard,
    }.get(request.user.role, student_dashboard)(request)


def student_dashboard(request):
    student, now = request.user, timezone.now()
    subject = current_subject(request)
    context = {"subject": subject}
    if subject:
        scores = analytics.student_scores(student, subject.concepts.all())
        context |= {
            "map": analytics.progress_map(subject, scores),
            "followups": [f for f in analytics.pending_followups(student) if f.concept.subject_id == subject.pk],
            "announcements": subject.announcements.select_related("author")[:3],
            "assignments": subject.assignments.filter(due_at__gte=now)
            .exclude(submissions__student=student)
            .order_by("due_at")[:4],
            "exams": subject.exams.filter(closes_at__gt=now)
            .exclude(attempts__student=student, attempts__submitted_at__isnull=False)
            .order_by("opens_at")[:4],
            "appointments": student.appointments.filter(
                starts_at__gte=now, status__in=["REQUESTED", "CONFIRMED"]
            ).select_related("teacher", "concept")[:4],
        }
    return render(request, "courses/student_dashboard.html", context)


def teacher_dashboard(request):
    subject = current_subject(request)
    context = {"subject": subject}
    if subject:
        context |= {
            "rows": [r for r in analytics.confusion_map(subject) if r["index"] is not None][:4],
            "map": analytics.progress_map(subject, analytics.class_scores(subject)),
            "flags": ConfusionFlag.objects.filter(concept__subject=subject, resolved=False).select_related(
                "student", "concept"
            )[:5],
            "to_grade": Submission.objects.filter(assignment__subject=subject, marks=None).count(),
            "requests": Appointment.objects.filter(
                teacher=request.user, status="REQUESTED", starts_at__gte=timezone.now()
            ).count(),
            "students": subject.enrolments.count(),
            "open_flags": ConfusionFlag.objects.filter(concept__subject=subject, resolved=False).count(),
        }
    return render(request, "courses/teacher_dashboard.html", context)


def admin_dashboard(request):
    subjects = Subject.objects.select_related("teacher").order_by("name")
    rows = []
    for subject in subjects:
        confusion = [r for r in analytics.confusion_map(subject) if r["index"] is not None]
        rows.append(
            {
                "subject": subject,
                "students": subject.enrolments.count(),
                "concepts": subject.concepts.count(),
                "interventions": Intervention.objects.filter(concept__subject=subject).count(),
                "worst": confusion[0] if confusion else None,
            }
        )
    counts = User.objects.filter(is_active=True).aggregate(
        students=Count("pk", filter=Q(role="student")), teachers=Count("pk", filter=Q(role="teacher"))
    )
    return render(
        request,
        "courses/admin_dashboard.html",
        {"rows": rows, "counts": counts, "unassigned": sum(s.teacher_id is None for s in subjects)},
    )


def guardian_dashboard(request):
    if not settings.GUARDIAN_PORTAL:
        raise PermissionDenied
    children = []
    for link in request.user.guardian_links.select_related("student"):
        children.append(
            {
                "student": link.student,
                "subjects": [
                    {
                        "subject": e.subject,
                        "attendance": analytics.attendance_rate(link.student, e.subject),
                        "overall": analytics.subject_record(link.student, e.subject)["overall"],
                    }
                    for e in link.student.enrolments.select_related("subject")
                ],
            }
        )
    return render(request, "courses/guardian_dashboard.html", {"children": children})


# Files


def serve_file(request, field, download=False):
    """Send an uploaded file, honouring Range requests so videos can seek."""
    if not field or not field.storage.exists(field.name):
        raise Http404("This file is missing.")
    content_type = mimetypes.guess_type(field.name)[0] or "application/octet-stream"
    size = field.size
    wanted = re.fullmatch(r"bytes=(\d+)-(\d*)", request.headers.get("Range", ""))
    if wanted and not download:
        start = int(wanted[1])
        end = min(int(wanted[2]) if wanted[2] else size - 1, size - 1)
        if start > end:
            return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})

        def chunks(handle, left):
            with handle:
                handle.seek(start)
                while left > 0 and (data := handle.read(min(64 * 1024, left))):
                    left -= len(data)
                    yield data

        response = StreamingHttpResponse(
            chunks(field.storage.open(field.name), end - start + 1), status=206, content_type=content_type
        )
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
        response["Content-Length"] = end - start + 1
    else:
        response = FileResponse(
            field.storage.open(field.name),
            as_attachment=download,
            filename=field.name.rsplit("/", 1)[-1],
            content_type=content_type,
        )
    response["Accept-Ranges"] = "bytes"
    response["Cache-Control"] = "private"
    return response


@login_required
@xframe_options_sameorigin
def material_file(request, material_id):
    material = get_object_or_404(
        LectureMaterial.objects.filter(concept__subject__in=subjects_for(request.user)), pk=material_id
    )
    return serve_file(request, material.uploaded_file)


@login_required
def submission_file(request, submission_id):
    submission = get_object_or_404(Submission.objects.select_related("assignment"), pk=submission_id)
    subject = submission.assignment.subject
    is_reader = request.user.role in ("teacher", "admin") and subjects_for(request.user).filter(pk=subject.pk).exists()
    if submission.student != request.user and not is_reader:
        raise Http404
    return serve_file(request, submission.file, download=True)


# Shared subject pages


@login_required
def announcements(request):
    subject = current_subject(request)
    return render(
        request,
        "courses/announcements.html",
        {
            "subject": subject,
            "announcements": Announcement.objects.filter(subject=subject).select_related("author"),
            "can_post": subject and subjects_for(request.user, manage=True).filter(pk=subject.pk).exists()
            if request.user.role != "student"
            else False,
        },
    )


@role_required("student", "teacher", "admin")
def concept_history(request, concept_id):
    concept = concept_for(request.user, concept_id)
    students = User.objects.filter(enrolments__subject=concept.subject).order_by("first_name", "username")
    student = request.user
    if request.user.role != "student":
        chosen = request.GET.get("student", "")
        student = get_object_or_404(students, pk=chosen) if chosen.isdigit() else None
    data = analytics.history(concept, student)
    snapshot = concept.score_snapshots.filter(student=student).first() if student else None
    return render(
        request,
        "courses/history.html",
        {
            "concept": concept,
            "student": student,
            "students": students if request.user.role != "student" else None,
            "snapshot": snapshot,
            "events": data["events"],
            "points": data["points"],
            "chart": {
                "points": [{"x": at.timestamp() * 1000, "y": round(score, 1)} for at, score in data["points"]],
                "events": [
                    {"x": e["at"].timestamp() * 1000, "kind": e["kind"], "text": e["text"]} for e in data["events"]
                ],
            },
        },
    )


# Messages


def contacts_for(user):
    """Everyone this user may write to, as (subject, person) pairs."""
    if user.role == "student":
        pairs = [(s, tutor_for(user, s)) for s in subjects_for(user).select_related("teacher")]
        return [(s, t) for s, t in pairs if t]
    if user.role == "teacher":
        pairs = []
        for subject in subjects_for(user):
            for e in subject.enrolments.select_related("student", "group__mentor", "subject__teacher"):
                if ((e.group and e.group.mentor) or e.subject.teacher) == user:
                    pairs.append((subject, e.student))
        return pairs
    return []


@role_required("student", "teacher")
def inbox(request):
    unread = dict(
        Message.objects.filter(recipient=request.user, read_at=None)
        .values_list("sender")
        .annotate(n=Count("pk"))
        .order_by()
    )
    threads = []
    for subject, person in contacts_for(request.user):
        last = (
            Message.objects.filter(subject=subject)
            .filter(Q(sender=person, recipient=request.user) | Q(sender=request.user, recipient=person))
            .last()
        )
        threads.append({"subject": subject, "person": person, "last": last, "unread": unread.get(person.pk, 0)})
    threads.sort(key=lambda t: t["last"].sent_at.timestamp() if t["last"] else 0, reverse=True)
    return render(request, "courses/inbox.html", {"threads": threads})


@role_required("student", "teacher")
def conversation(request, subject_id, user_id):
    match = [(s, p) for s, p in contacts_for(request.user) if s.pk == subject_id and p.pk == user_id]
    if not match:
        raise Http404
    subject, person = match[0]
    form = MessageForm(request.POST or None, subject=subject, initial={"concept": request.GET.get("concept")})
    if request.method == "POST" and form.is_valid():
        message = form.save(commit=False)
        message.sender, message.recipient = request.user, person
        message.save()
        if request.user.role == "teacher" and message.concept:
            log_contact(message.concept, request.user, person, "Message", "Wrote to the student about this concept")
        return redirect(request.path)
    Message.objects.filter(subject=subject, sender=person, recipient=request.user, read_at=None).update(
        read_at=timezone.now()
    )
    thread = Message.objects.filter(subject=subject).filter(
        Q(sender=person, recipient=request.user) | Q(sender=request.user, recipient=person)
    )
    return render(
        request,
        "courses/conversation.html",
        {"subject": subject, "person": person, "thread": thread.select_related("sender", "concept"), "form": form},
    )


def log_contact(concept, teacher, student, kind, notes, followup=False):
    """Count one-to-one contact as an intervention, once per student, concept and day."""
    today = Intervention.objects.filter(
        concept=concept, teacher=teacher, student=student, intervention_type=kind, created_at__date=timezone.localdate()
    )
    if not today.exists():
        Intervention.objects.create(
            concept=concept,
            teacher=teacher,
            student=student,
            intervention_type=kind,
            clarification_notes=notes,
            followup_open=followup,
            index_before=analytics.concept_index(concept),
        )


# Appointments


@role_required("student", "teacher")
def appointments(request):
    if request.user.role == "teacher":
        rows = Appointment.objects.filter(teacher=request.user).select_related("student", "concept")
        return render(request, "courses/appointments.html", {"rows": rows})
    initial = {"concept": request.GET.get("concept")}
    flag = (
        ConfusionFlag.objects.filter(student=request.user, resolved=False, concept=initial["concept"]).first()
        if (initial["concept"] or "").isdigit()
        else ConfusionFlag.objects.filter(student=request.user, resolved=False).first()
    )
    if flag:
        initial = {"concept": flag.concept_id, "note": flag.note}
    concepts = Concept.objects.filter(subject__in=subjects_for(request.user))
    form = AppointmentForm(request.POST or None, concepts=concepts, initial=initial)
    if request.method == "POST" and form.is_valid():
        appointment = form.save(commit=False)
        appointment.student = request.user
        appointment.teacher = tutor_for(request.user, appointment.concept.subject)
        if appointment.teacher is None:
            form.add_error("concept", "This subject has no teacher yet.")
        elif clashes(appointment):
            form.add_error("starts_at", "Your teacher is already booked then. Pick another time.")
        else:
            appointment.save()
            messages.success(request, f"Requested a session with {appointment.teacher}")
            return redirect("courses:appointments")
    rows = request.user.appointments.select_related("teacher", "concept")
    return render(request, "courses/appointments.html", {"rows": rows, "form": form})


def clashes(appointment):
    return (
        Appointment.objects.filter(
            teacher=appointment.teacher,
            status=Appointment.Status.CONFIRMED,
            starts_at__gt=appointment.starts_at - Appointment.LENGTH,
            starts_at__lt=appointment.starts_at + Appointment.LENGTH,
        )
        .exclude(pk=appointment.pk)
        .exists()
    )


@role_required("student", "teacher")
@require_POST
def appointment_update(request, appointment_id):
    Status = Appointment.Status
    if request.user.role == "student":
        appointment = get_object_or_404(Appointment, pk=appointment_id, student=request.user)
        allowed = {Status.REQUESTED: [Status.CANCELLED], Status.CONFIRMED: [Status.CANCELLED]}
    else:
        appointment = get_object_or_404(Appointment, pk=appointment_id, teacher=request.user)
        allowed = {
            Status.REQUESTED: [Status.CONFIRMED, Status.DECLINED],
            Status.CONFIRMED: [Status.COMPLETED, Status.CANCELLED],
        }
    status = request.POST.get("status")
    if status not in allowed.get(appointment.status, []):
        messages.error(request, "That appointment has already changed. Check its status below.")
    elif status == Status.CONFIRMED and clashes(appointment):
        messages.error(request, "You already have a confirmed session at that time.")
    else:
        appointment.status = status
        appointment.save(update_fields=["status"])
        if status == Status.COMPLETED:
            log_contact(
                appointment.concept,
                request.user,
                appointment.student,
                "Appointment",
                appointment.note or "One-to-one session",
                followup=appointment.concept.questions.filter(is_followup=True).exists(),
            )
        messages.success(request, f"Appointment {appointment.get_status_display().lower()}")
    return redirect("courses:appointments")
