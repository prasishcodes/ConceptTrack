from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import (
    Announcement,
    AnswerOption,
    Appointment,
    Assignment,
    Concept,
    Enrolment,
    Exam,
    GuardianLink,
    Intervention,
    LectureMaterial,
    Message,
    Misconception,
    Question,
    StudentGroup,
    Subject,
    Submission,
)

INTERVENTION_TYPES = ["Re-teaching session", "Worked example", "Lab walkthrough", "Clarification notes"]


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self):
        super().__init__(format="%Y-%m-%dT%H:%M")


def people(role):
    return get_user_model().objects.filter(role=role, is_active=True).order_by("first_name", "username")


class PlainForm(forms.ModelForm):
    """House style: no colons after labels, readable empty choices."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, label_suffix="", **kwargs)
        for field in self.fields.values():
            if isinstance(field, forms.ModelChoiceField) and field.empty_label:
                field.empty_label = "Choose one" if field.required else "None"


class SubjectForm(PlainForm):
    """Base for everything that belongs to a subject: limits the choices to it and fills it in."""

    def __init__(self, *args, subject=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.subject = subject
        if "concept" in self.fields:
            self.fields["concept"].queryset = subject.concepts.all()
        if any(f.name == "subject" for f in self._meta.model._meta.fields):
            self.instance.subject = subject

    def validate_unique(self):
        # the subject is not a form field, so Django would leave it out of its uniqueness check
        try:
            self.instance.validate_unique()
        except ValidationError as error:
            self._update_errors(error)


class ConceptForm(SubjectForm):
    class Meta:
        model = Concept
        fields = ["name", "description", "order", "is_major", "prerequisites"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "prerequisites": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["prerequisites"].queryset = self.subject.concepts.exclude(pk=self.instance.pk)

    def clean_prerequisites(self):
        chosen = self.cleaned_data["prerequisites"]
        if self.instance.pk:
            circular = [c.name for c in chosen if self.instance.would_cycle(c)]
            if circular:
                raise ValidationError(f"{', '.join(circular)} already depends on this concept.")
        return chosen


class MaterialForm(SubjectForm):
    class Meta:
        model = LectureMaterial
        fields = ["concept", "title", "uploaded_file"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["uploaded_file"].required = True


class MisconceptionForm(SubjectForm):
    class Meta:
        model = Misconception
        fields = ["concept", "label", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class QuestionForm(SubjectForm):
    class Meta:
        model = Question
        fields = ["concept", "prompt", "difficulty", "is_exam_bank", "is_followup"]
        widgets = {"prompt": forms.Textarea(attrs={"rows": 3})}


class BaseOptionFormSet(forms.BaseInlineFormSet):
    def __init__(self, *args, subject, **kwargs):
        self.subject = subject
        super().__init__(*args, **kwargs)

    def add_fields(self, form, index):
        super().add_fields(form, index)
        form.fields["misconception"].queryset = Misconception.objects.filter(
            concept__subject=self.subject
        ).select_related("concept")

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        kept = [f.cleaned_data for f in self.forms if f.cleaned_data.get("text") and not f.cleaned_data.get("DELETE")]
        if len(kept) < 2:
            raise ValidationError("Give at least two options.")
        if sum(o["is_correct"] for o in kept) != 1:
            raise ValidationError("Mark exactly one option as correct.")
        if any(o["is_correct"] and o["misconception"] for o in kept):
            raise ValidationError("The correct option cannot carry a misconception.")


OptionFormSet = forms.inlineformset_factory(
    Question,
    AnswerOption,
    form=PlainForm,
    formset=BaseOptionFormSet,
    fields=["text", "is_correct", "misconception"],
    extra=4,
    max_num=6,
)


class AnnouncementForm(SubjectForm):
    class Meta:
        model = Announcement
        fields = ["title", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 5})}


class AssignmentForm(SubjectForm):
    class Meta:
        model = Assignment
        fields = ["title", "concept", "description", "due_at", "max_marks"]
        widgets = {"description": forms.Textarea(attrs={"rows": 5}), "due_at": DateTimeInput()}


class ExamForm(SubjectForm):
    class Meta:
        model = Exam
        fields = ["title", "instructions", "opens_at", "closes_at", "duration_minutes", "questions"]
        widgets = {
            "instructions": forms.Textarea(attrs={"rows": 3}),
            "opens_at": DateTimeInput(),
            "closes_at": DateTimeInput(),
            "questions": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["questions"]
        field.queryset = (
            Question.objects.filter(concept__subject=self.subject, is_exam_bank=True, options__is_correct=True)
            .select_related("concept")
            .distinct()
            .order_by("-concept__is_major", "concept__order", "id")
        )
        field.label_from_instance = lambda q: (
            f"{q.concept.name}{' (major)' if q.concept.is_major else ''}, {q.get_difficulty_display()}: {q.prompt}"
        )
        field.help_text = "Questions come from the exam bank"

    def clean(self):
        data = super().clean()
        if data.get("opens_at") and data.get("closes_at") and data["closes_at"] <= data["opens_at"]:
            self.add_error("closes_at", "The exam has to close after it opens.")
        if self.instance.pk and "questions" in self.changed_data and self.instance.attempts.exists():
            self.add_error("questions", "Students have started this exam, so its questions can no longer change.")
        return data


class SubjectAdminForm(PlainForm):
    class Meta:
        model = Subject
        fields = ["name", "code", "description", "teacher"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, subject=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teacher"].queryset = people("teacher")


class GroupForm(SubjectForm):
    class Meta:
        model = StudentGroup
        fields = ["name", "mentor"]
        help_texts = {"mentor": "Receives this group's messages and appointments instead of the subject teacher"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mentor"].queryset = people("teacher")


class EnrolmentForm(SubjectForm):
    class Meta:
        model = Enrolment
        fields = ["student", "group"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["student"].queryset = people("student")
        self.fields["group"].queryset = self.subject.groups.all()


class GuardianForm(PlainForm):
    class Meta:
        model = GuardianLink
        fields = ["guardian", "student"]

    def __init__(self, *args, subject=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["guardian"].queryset = people("guardian")
        self.fields["student"].queryset = people("student")


class InterventionForm(SubjectForm):
    intervention_type = forms.ChoiceField(label="What you did", choices=[(t, t) for t in INTERVENTION_TYPES])
    resolve_flags = forms.BooleanField(label="Resolve the open confusion flags", required=False, initial=True)

    class Meta:
        model = Intervention
        fields = ["concept", "intervention_type", "student", "clarification_notes", "followup_open"]
        labels = {
            "student": "Who received it",
            "clarification_notes": "Notes",
            "followup_open": "Issue the follow-up quiz",
        }
        widgets = {"clarification_notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["student"].queryset = people("student").filter(enrolments__subject=self.subject)
        self.fields["student"].empty_label = "Whole class"
        self.fields["student"].help_text = ""
        self.initial.setdefault("followup_open", True)

    def clean(self):
        data = super().clean()
        concept = data.get("concept")
        if concept and data.get("followup_open") and not concept.questions.filter(is_followup=True).exists():
            self.add_error("followup_open", f"{concept.name} has no follow-up questions yet. Add some first.")
        return data


class SubmissionForm(PlainForm):
    class Meta:
        model = Submission
        fields = ["text", "file"]
        widgets = {"text": forms.Textarea(attrs={"rows": 8})}

    def clean(self):
        data = super().clean()
        if not self.errors and not data.get("text") and not data.get("file"):
            raise ValidationError("Write an answer or attach a file.")
        return data


class GradeForm(PlainForm):
    class Meta:
        model = Submission
        fields = ["marks", "feedback"]
        widgets = {"feedback": forms.Textarea(attrs={"rows": 2})}

    def clean_marks(self):
        marks = self.cleaned_data["marks"]
        if marks is not None and marks > self.instance.assignment.max_marks:
            raise ValidationError(f"The maximum is {self.instance.assignment.max_marks}.")
        return marks


class AppointmentForm(PlainForm):
    class Meta:
        model = Appointment
        fields = ["concept", "starts_at", "note"]
        labels = {"starts_at": "Preferred time (30 minutes)", "note": "What to go over"}
        widgets = {"starts_at": DateTimeInput()}

    def __init__(self, *args, concepts, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["concept"].queryset = concepts

    def clean_starts_at(self):
        if self.cleaned_data["starts_at"] <= timezone.now():
            raise ValidationError("Pick a time in the future.")
        return self.cleaned_data["starts_at"]


class MessageForm(SubjectForm):
    class Meta:
        model = Message
        fields = ["concept", "body"]
        labels = {"concept": "About", "body": "Message"}
        widgets = {"body": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["concept"].empty_label = "The subject in general"
