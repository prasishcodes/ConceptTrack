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
