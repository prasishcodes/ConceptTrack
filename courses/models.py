from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

MAX_UPLOAD_MB = 200


def validate_upload_size(upload):
    if upload.size > MAX_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"Files can be at most {MAX_UPLOAD_MB} MB.")


class DifficultyLevel(models.TextChoices):
    EASY = "EASY", "Easy"
    MEDIUM = "MEDIUM", "Medium"
    HARD = "HARD", "Hard"


class SlidePromptAction(models.TextChoices):
    TAKEN = "TAKEN", "Taken"
    SKIPPED = "SKIPPED", "Skipped"


class TrendLabel(models.TextChoices):
    IMPROVING = "IMPROVING", "Improving"
    STABLE = "STABLE", "Stable"
    DECLINING = "DECLINING", "Declining"


class Subject(models.Model):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30, blank=True, default="")
    description = models.TextField(blank=True, default="")
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="taught_subjects",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class StudentGroup(models.Model):
    name = models.CharField(max_length=80)
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="groups",
    )
    mentor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mentored_groups",
    )

    class Meta:
        unique_together = ("subject", "name")

    def __str__(self):
        return f"{self.subject.name} - {self.name}"


class Enrolment(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="enrolments",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="enrolments",
    )
    group = models.ForeignKey(
        StudentGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="enrolments",
    )
    enrolled_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("student", "subject")

    def __str__(self):
        return f"{self.student} in {self.subject}"


class Concept(models.Model):
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="concepts",
    )
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    order = models.PositiveIntegerField(default=1)
    is_major = models.BooleanField("major exam topic", default=False)
    prerequisites = models.ManyToManyField(
        "self",
        through="ConceptPrerequisite",
        symmetrical=False,
        related_name="dependent_concepts",
        blank=True,
    )

    class Meta:
        ordering = ["order", "id"]
        unique_together = ("subject", "name")

    def would_cycle(self, required):
        seen, queue = set(), [required.pk]
        while queue:
            pk = queue.pop()
            if pk == self.pk:
                return True
            if pk not in seen:
                seen.add(pk)
                queue += ConceptPrerequisite.objects.filter(concept_id=pk).values_list("requires_id", flat=True)
        return False

    def __str__(self):
        return self.name


class ConceptPrerequisite(models.Model):
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="prerequisite_links",
    )
    requires = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="required_by_links",
    )

    class Meta:
        unique_together = ("concept", "requires")

    def clean(self):
        if self.concept_id and self.requires_id and self.concept.would_cycle(self.requires):
            raise ValidationError("This link would make the prerequisites circular.")

    def __str__(self):
        return f"{self.concept.name} requires {self.requires.name}"


class LectureMaterial(models.Model):
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="materials",
    )
    title = models.CharField(max_length=160)
    file_path = models.CharField(max_length=255, blank=True, default="")
    uploaded_file = models.FileField(
        upload_to="lecture_materials/",
        blank=True,
        null=True,
        validators=[FileExtensionValidator(["pdf", "mp4", "webm"]), validate_upload_size],
        help_text="PDF slides, or an MP4 or WebM lecture recording",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    @property
    def is_video(self):
        return bool(self.uploaded_file) and self.uploaded_file.name.lower().endswith((".mp4", ".webm"))

    def __str__(self):
        return f"{self.title} ({self.concept.name})"


class SlidePromptLog(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="slide_prompt_logs",
    )
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="slide_prompt_logs",
    )
    action = models.CharField(
        max_length=10,
        choices=SlidePromptAction.choices,
    )
    logged_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.student} - {self.concept} ({self.action})"


class Misconception(models.Model):
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="misconceptions",
    )
    label = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")

    class Meta:
        unique_together = ("concept", "label")

    def __str__(self):
        return f"{self.label} [{self.concept.name}]"


class Question(models.Model):
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="questions",
    )
    prompt = models.TextField()
    difficulty = models.CharField(
        max_length=10,
        choices=DifficultyLevel.choices,
        default=DifficultyLevel.EASY,
    )
    is_exam_bank = models.BooleanField(
        "exam bank only", default=False, help_text="Kept out of practice quizzes and offered when building exams"
    )
    is_followup = models.BooleanField(
        "follow-up only", default=False, help_text="Used only in follow-up quizzes after an intervention"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"[{self.difficulty}] {self.prompt[:60]}"


class AnswerOption(models.Model):
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="options",
    )
    text = models.CharField(max_length=255)
    is_correct = models.BooleanField(default=False)
    misconception = models.ForeignKey(
        Misconception,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="answer_options",
    )

    def __str__(self):
        return f"{self.text[:50]} ({'Correct' if self.is_correct else 'Distractor'})"


class QuizAttempt(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="quiz_attempts",
    )
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="quiz_attempts",
    )
    difficulty = models.CharField(
        max_length=10,
        choices=DifficultyLevel.choices,
        default=DifficultyLevel.EASY,
    )
    score = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    is_post_intervention = models.BooleanField(default=False)
    exam_attempt = models.ForeignKey(
        "ExamAttempt",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="concept_results",
    )
    submitted_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"{self.student} - {self.concept} ({self.score:.1f}%)"


class QuizAnswer(models.Model):
    attempt = models.ForeignKey(
        QuizAttempt,
        on_delete=models.CASCADE,
        related_name="answers",
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.CASCADE,
        related_name="quiz_answers",
    )
    selected_option = models.ForeignKey(
        AnswerOption,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="quiz_answers",
    )
    is_correct = models.BooleanField(default=False)

    class Meta:
        unique_together = ("attempt", "question")

    def __str__(self):
        return f"Attempt #{self.attempt_id} - Q#{self.question_id}"


class ConceptScoreSnapshot(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="concept_score_snapshots",
    )
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="score_snapshots",
    )
    score = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    recommended_difficulty = models.CharField(
        max_length=10,
        choices=DifficultyLevel.choices,
        default=DifficultyLevel.EASY,
    )
    trend = models.CharField(
        max_length=12,
        choices=TrendLabel.choices,
        default=TrendLabel.STABLE,
    )
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-recorded_at"]

    def __str__(self):
        return f"{self.student} - {self.concept}: {self.score:.1f}% ({self.trend})"


class ConfusionFlag(models.Model):
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="confusion_flags",
    )
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="confusion_flags",
    )
    note = models.CharField(max_length=255, blank=True, default="")
    resolved = models.BooleanField(default=False)
    flagged_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-flagged_at"]

    def __str__(self):
        return f"Flag: {self.student} on {self.concept}"


class Intervention(models.Model):
    concept = models.ForeignKey(
        Concept,
        on_delete=models.CASCADE,
        related_name="interventions",
    )
    teacher = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="interventions",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="received_interventions",
        help_text="Empty when the whole class received it",
    )
    intervention_type = models.CharField(max_length=80, default="Clarification & Follow-Up")
    clarification_notes = models.TextField()
    followup_open = models.BooleanField(default=False)
    index_before = models.FloatField("Confusion Index when logged", null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.intervention_type} on {self.concept.name}"


class ImprovementRecord(models.Model):
    intervention = models.ForeignKey(
        Intervention,
        on_delete=models.CASCADE,
        related_name="improvement_records",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="improvement_records",
    )
    before_score = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    after_score = models.FloatField(
        validators=[MinValueValidator(0.0), MaxValueValidator(100.0)],
    )
    measured_at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = ("intervention", "student")

    @property
    def score_delta(self):
        return round(self.after_score - self.before_score, 1)

    def __str__(self):
        return f"{self.student}: {self.before_score:.1f}% -> {self.after_score:.1f}%"


class InterventionRating(models.Model):
    intervention = models.ForeignKey(
        Intervention,
        on_delete=models.CASCADE,
        related_name="ratings",
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="intervention_ratings",
    )
    stars = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
    )
    comment = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("intervention", "student")

    def __str__(self):
        return f"{self.stars}/5 on {self.intervention}"


class Announcement(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="announcements")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    title = models.CharField(max_length=160)
    body = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class Exam(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="exams")
    title = models.CharField(max_length=160)
    instructions = models.TextField(blank=True, default="")
    opens_at = models.DateTimeField()
    closes_at = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField(default=60, validators=[MinValueValidator(1)])
    questions = models.ManyToManyField(Question, related_name="exams")

    class Meta:
        ordering = ["-opens_at"]

    @property
    def is_open(self):
        return self.opens_at <= timezone.now() < self.closes_at

    @property
    def is_closed(self):
        return timezone.now() >= self.closes_at

    def __str__(self):
        return self.title


class ExamAttempt(models.Model):
    GRACE = timedelta(seconds=60)

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="exam_attempts")
    started_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0.0), MaxValueValidator(100.0)])

    class Meta:
        unique_together = ("exam", "student")

    @property
    def deadline(self):
        return min(self.started_at + timedelta(minutes=self.exam.duration_minutes), self.exam.closes_at)

    @property
    def is_late(self):
        return bool(self.submitted_at) and self.submitted_at > self.deadline + self.GRACE

    def __str__(self):
        return f"{self.student} - {self.exam}"


class Assignment(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="assignments")
    concept = models.ForeignKey(Concept, on_delete=models.SET_NULL, null=True, blank=True, related_name="assignments")
    title = models.CharField(max_length=160)
    description = models.TextField()
    due_at = models.DateTimeField()
    max_marks = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["-due_at"]

    def __str__(self):
        return self.title


class Submission(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="submissions")
    text = models.TextField("written answer", blank=True, default="")
    file = models.FileField(
        upload_to="submissions/",
        blank=True,
        validators=[
            FileExtensionValidator(["pdf", "docx", "zip", "txt", "c", "h", "cpp", "py", "java"]),
            validate_upload_size,
        ],
    )
    submitted_at = models.DateTimeField(default=timezone.now)
    marks = models.FloatField(null=True, blank=True, validators=[MinValueValidator(0.0)])
    feedback = models.TextField(blank=True, default="")

    class Meta:
        unique_together = ("assignment", "student")

    @property
    def is_late(self):
        return self.submitted_at > self.assignment.due_at

    @property
    def percent(self):
        return None if self.marks is None else round(100 * self.marks / self.assignment.max_marks, 1)

    def __str__(self):
        return f"{self.student} - {self.assignment}"


class Appointment(models.Model):
    LENGTH = timedelta(minutes=30)

    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        CONFIRMED = "CONFIRMED", "Confirmed"
        DECLINED = "DECLINED", "Declined"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="appointments")
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="teaching_appointments")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="appointments")
    starts_at = models.DateTimeField()
    note = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)

    class Meta:
        ordering = ["starts_at"]

    def __str__(self):
        return f"{self.student} with {self.teacher} on {self.concept}"


class Message(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="messages")
    concept = models.ForeignKey(Concept, on_delete=models.SET_NULL, null=True, blank=True, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="received_messages")
    body = models.TextField()
    sent_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["sent_at"]

    def __str__(self):
        return f"{self.sender} to {self.recipient}: {self.body[:40]}"


class AssistantExchange(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assistant_exchanges")
    concept = models.ForeignKey(Concept, on_delete=models.CASCADE, related_name="assistant_exchanges")
    question = models.TextField()
    answer = models.TextField()
    asked_at = models.DateTimeField(default=timezone.now)
    stars = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    comment = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["asked_at"]

    def __str__(self):
        return f"{self.student} on {self.concept}: {self.question[:40]}"


class VideoProgress(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    material = models.ForeignKey(LectureMaterial, on_delete=models.CASCADE, related_name="video_progress")
    seconds = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("student", "material")


class GuardianLink(models.Model):
    guardian = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guardian_links")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guardians")

    class Meta:
        unique_together = ("guardian", "student")

    def __str__(self):
        return f"{self.guardian} for {self.student}"


class AttendanceRecord(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="attendance")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField()
    present = models.BooleanField(default=False)

    class Meta:
        unique_together = ("subject", "student", "date")

    def __str__(self):
        return f"{self.student} {self.date}: {'present' if self.present else 'absent'}"
