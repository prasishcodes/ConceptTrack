"""Who may see what. Every view gets its objects through these helpers."""
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404

from .models import Concept, Enrolment, Message, Subject


def role_required(*roles):
    def decorator(view):
        @login_required
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.user.role not in roles:
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapped

    return decorator


student_only = role_required("student")
staff_only = role_required("teacher", "admin")


def subjects_for(user, manage=False):
    """Subjects a user can open. With manage=True, only those whose content they may edit."""
    if user.role == "admin":
        return Subject.objects.order_by("name")
    if user.role == "teacher":
        scope = Q(teacher=user) if manage else Q(teacher=user) | Q(groups__mentor=user)
        return Subject.objects.filter(scope).distinct().order_by("name")
    if user.role == "student":
        return Subject.objects.filter(enrolments__student=user).order_by("name")
    return Subject.objects.none()


def current_subject(request, manage=False):
    """The subject named in ?subject=, or the user's first one."""
    subjects = subjects_for(request.user, manage)
    chosen = request.GET.get("subject")
    if chosen:
        return get_object_or_404(subjects, pk=chosen if chosen.isdigit() else 0)
    return subjects.first()


def concept_for(user, concept_id):
    return get_object_or_404(
        Concept.objects.select_related("subject").filter(subject__in=subjects_for(user)), pk=concept_id
    )


def tutor_for(student, subject):
    """The group's mentor when there is one, otherwise the subject teacher."""
    enrolment = Enrolment.objects.select_related("group__mentor").filter(student=student, subject=subject).first()
    if enrolment and enrolment.group and enrolment.group.mentor:
        return enrolment.group.mentor
    return subject.teacher


def navigation(request):
    user = request.user
    if not user.is_authenticated:
        return {}
    return {
        "unread_messages": Message.objects.filter(recipient=user, read_at=None).count(),
        "guardian_portal": settings.GUARDIAN_PORTAL,
        "all_subjects": subjects_for(user),
    }
