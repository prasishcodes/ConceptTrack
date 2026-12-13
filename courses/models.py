from django.conf import settings
from django.db import models

User = settings.AUTH_USER_MODEL


class Subject(models.Model):
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=20, unique=True)
    teacher = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="subjects_taught",
        limit_choices_to={"role": "teacher"},
    )

    def __str__(self):
        return f"{self.code} {self.name}"


class StudentGroup(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="groups")
    mentor = models.ForeignKey(
        User, on_delete=models.PROTECT, related_name="mentored_groups",
        limit_choices_to={"role": "teacher"},
    )
    name = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.subject.code}: {self.name}"


class Enrolment(models.Model):
    student = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="enrolments",
        limit_choices_to={"role": "student"},
    )
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="enrolments")
    group = models.ForeignKey(StudentGroup, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["student", "subject"], name="one_enrolment_per_subject"),
        ]

    def __str__(self):
        return f"{self.student} in {self.subject.code}"


class Concept(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="concepts")
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    prerequisites = models.ManyToManyField(
        "self", through="ConceptPrerequisite", through_fields=("concept", "requires"),
        symmetrical=False, related_name="dependants", blank=True,
    )

    class Meta:
        ordering = ["subject", "name"]
        constraints = [
            models.UniqueConstraint(fields=["subject", "name"], name="unique_concept_per_subject"),
        ]

    def __str__(self):
        return self.name


class ConceptPrerequisite(models.Model):
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="prerequisite_links")
    requires = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="dependant_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["concept", "requires"], name="unique_prerequisite"),
            models.CheckConstraint(condition=~models.Q(concept=models.F("requires")), name="no_self_prerequisite"),
        ]

    def __str__(self):
        return f"{self.concept} requires {self.requires}"


class LectureMaterial(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="materials")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="materials")
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to="lectures/")
    uploaded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title