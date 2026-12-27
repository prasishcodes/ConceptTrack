from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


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
    uploaded_file = models.FileField(upload_to="lecture_materials/", blank=True, null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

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
    logged_at = models.DateTimeField(auto_now_add=True)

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
    is_exam_bank = models.BooleanField(default=False)
    is_followup = models.BooleanField(default=False)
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
    submitted_at = models.DateTimeField(auto_now_add=True)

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
    recorded_at = models.DateTimeField(auto_now_add=True)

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
    flagged_at = models.DateTimeField(auto_now_add=True)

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
    intervention_type = models.CharField(max_length=80, default="Clarification & Follow-Up")
    clarification_notes = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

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
    measured_at = models.DateTimeField(auto_now_add=True)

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
