import random
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from courses import analytics
from courses.models import (
    Announcement,
    AnswerOption,
    Assignment,
    AttendanceRecord,
    Concept,
    ConceptPrerequisite,
    ConfusionFlag,
    Enrolment,
    Exam,
    ExamAttempt,
    GuardianLink,
    Intervention,
    InterventionRating,
    LectureMaterial,
    Misconception,
    Question,
    StudentGroup,
    Subject,
    Submission,
)

from ._cs101 import CONCEPTS, MISCONCEPTIONS, QUESTIONS, SLIDES, slides_pdf

DEMO_PASSWORD = "concepttrack-demo"  # local demonstration only, the command refuses to run with DEBUG off

SIMULATED = [
    ("Bibek", "Karki"), ("Nisha", "Gurung"), ("Rohan", "Thapa"), ("Asmita", "Rai"), ("Suman", "Adhikari"),
    ("Priya", "Shah"), ("Dipesh", "Lama"), ("Kritika", "Bhandari"), ("Anil", "Chaudhary"), ("Sabina", "KC"),
]  # fmt: skip


class Command(BaseCommand):
    help = "Create the CS101 course, demo accounts and simulated student results. Safe to run again."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Demo accounts share a known password, so this only runs with DJANGO_DEBUG=1.")
        self.random = random.Random(101)
        self.now = timezone.now()
        self.create_people()
        self.create_content()
        self.create_coursework()
        # students who already have results keep them untouched
        fresh = [s for s in self.students if not s.concept_score_snapshots.exists()]
        if fresh:
            self.simulate(fresh)
        self.stdout.write(self.style.SUCCESS(f"CS101 is ready. Simulated results for {len(fresh)} students."))
        self.stdout.write(
            f"Sign in as cs101_teacher, cs101_mentor, student_sita or guardian_demo, password {DEMO_PASSWORD}"
        )

    def person(self, username, first, last, role="student"):
        user, _ = get_user_model().objects.get_or_create(
            username=username, defaults={"first_name": first, "last_name": last}
        )
        user.role, user.is_simulated, user.is_staff = role, True, False
        if not user.password or not user.has_usable_password():
            user.set_password(DEMO_PASSWORD)
        user.save()
        return user

    def create_people(self):
        self.teacher = self.person("cs101_teacher", "Ramesh", "Shrestha", "teacher")
        self.mentor = self.person("cs101_mentor", "Maya", "Poudel", "teacher")
        guardian = self.person("guardian_demo", "Hari", "Tamang", "guardian")
        sita = self.person("student_sita", "Sita", "Tamang")
        self.students = [self.person("student_aarav", "Aarav", "Maharjan"), sita]
        self.students += [self.person(f"sim_{first.lower()}", first, last) for first, last in SIMULATED]
        GuardianLink.objects.get_or_create(guardian=guardian, student=sita)

        self.subject, _ = Subject.objects.get_or_create(
            name="Introduction to Programming (CS101)",
            defaults={
                "code": "CS101",
                "description": "Core programming fundamentals, control flow, functions, and pointers.",
                "teacher": self.teacher,
            },
        )
        group_a, _ = StudentGroup.objects.get_or_create(
            subject=self.subject, name="Group A", defaults={"mentor": self.teacher}
        )
        group_b, _ = StudentGroup.objects.get_or_create(
            subject=self.subject, name="Group B", defaults={"mentor": self.mentor}
        )
        for i, student in enumerate(self.students):
            Enrolment.objects.get_or_create(
                student=student, subject=self.subject, defaults={"group": group_a if i < 8 else group_b}
            )

    def create_content(self):
        self.concepts = {}
        for key, (name, description, order, major, requires) in CONCEPTS.items():
            concept, _ = Concept.objects.get_or_create(
                subject=self.subject,
                name=name,
                defaults={"description": description, "order": order, "is_major": major},
            )
            if major and not concept.is_major:  # courses seeded before this flag existed
                concept.is_major = True
                concept.save(update_fields=["is_major"])
            self.concepts[key] = concept
            for required in requires:
                ConceptPrerequisite.objects.get_or_create(concept=concept, requires=self.concepts[required])

        misconceptions = {}
        for key, (concept, label, description) in MISCONCEPTIONS.items():
            misconceptions[key], _ = Misconception.objects.get_or_create(
                concept=self.concepts[concept], label=label, defaults={"description": description}
            )
        for concept, level, use, prompt, correct, wrong in QUESTIONS:
            question, _ = Question.objects.get_or_create(
                concept=self.concepts[concept],
                prompt=prompt,
                defaults={"difficulty": level, "is_exam_bank": use == "exam", "is_followup": use == "followup"},
            )
            if not question.options.exists():
                AnswerOption.objects.create(question=question, text=correct, is_correct=True)
                for text, key in wrong:
                    AnswerOption.objects.create(question=question, text=text, misconception=misconceptions.get(key))
        for key, (title, pages) in SLIDES.items():
            material, _ = LectureMaterial.objects.get_or_create(concept=self.concepts[key], title=title)
            if not material.uploaded_file:
                material.uploaded_file.save(f"cs101_{key}.pdf", ContentFile(slides_pdf(title, pages)))

    def days(self, n):
        return self.now + timedelta(days=n)

    def create_coursework(self):
        bank = Question.objects.filter(concept__subject=self.subject, is_exam_bank=True)
        self.midterm, made = Exam.objects.get_or_create(
            subject=self.subject,
            title="Mid-term exam",
            defaults={"opens_at": self.days(-6), "closes_at": self.days(-5), "duration_minutes": 40},
        )
        if made:
            self.midterm.questions.set(bank)
        final, made = Exam.objects.get_or_create(
            subject=self.subject,
            title="End-of-unit exam: pointers and recursion",
            defaults={
                "opens_at": self.days(-1),
                "closes_at": self.days(21),
                "duration_minutes": 15,
                "instructions": "Read each listing line by line before you answer.",
            },
        )
        if made:
            final.questions.set(bank.filter(concept__is_major=True))
        self.marked, _ = Assignment.objects.get_or_create(
            subject=self.subject,
            title="Lab 3: a function library",
            defaults={
                "concept": self.concepts["funcs"],
                "description": "Write three functions that work on an array of marks: total, average and highest.",
                "due_at": self.days(-9),
                "max_marks": 20,
            },
        )
        Assignment.objects.get_or_create(
            subject=self.subject,
            title="Lab 5: swap with pointers",
            defaults={
                "concept": self.concepts["ptrs"],
                "description": "Write swap(int *a, int *b) and draw the memory before and after the call.",
                "due_at": self.days(10),
                "max_marks": 20,
            },
        )
        Announcement.objects.get_or_create(
            subject=self.subject,
            title="Extra session on pointers",
            defaults={
                "author": self.teacher,
                "body": "We drew stack frames for x and *p in Thursday's session. Take the follow-up quiz on Pointers & Memory so we can see whether it helped.",
                "created_at": self.days(-9),
            },
        )

    # Simulated results, run through the same scoring code as real attempts

    def answer(self, student, concept, questions, chance, **kwargs):
        picks = {}
        for q in questions:
            options = list(q.options.all())
            right = [o for o in options if o.is_correct]
            pool = right if self.random.random() < chance else [o for o in options if not o.is_correct]
            picks[q.pk] = self.random.choice(pool).pk
        level = kwargs.pop("level", analytics.recommended_level(student, concept))
        return analytics.record_attempt(student, concept, questions, picks, level, **kwargs)

    def simulate(self, students):
        base = {"vars": 0.88, "loops": 0.76, "funcs": 0.62, "ptrs": 0.36, "rec": 0.5}
        ability = {s.pk: self.random.uniform(-0.16, 0.16) for s in students}

        def chance(student, key, bonus=0.0):
            return min(0.97, max(0.05, base[key] + ability[student.pk] + bonus))

        def when(day):
            return self.days(day) + timedelta(minutes=self.random.randint(-240, 240))

        for week, (key, concept) in enumerate(self.concepts.items()):
            for student in students:
                for round_ in range(3):
                    if round_ and self.random.random() < 0.25:
                        continue
                    level = analytics.recommended_level(student, concept)
                    questions = list(concept.questions.filter(difficulty=level, is_exam_bank=False, is_followup=False))
                    self.answer(
                        student, concept, questions, chance(student, key, 0.04 * round_), at=when(-45 + 7 * week + 2 * round_)
                    )

        for student in students[1::3]:
            ConfusionFlag.objects.get_or_create(
                student=student,
                concept=self.concepts["ptrs"],
                defaults={"note": "Not sure when to write *p and when to write p", "flagged_at": self.days(-11)},
            )
        for student in students[::5]:
            ConfusionFlag.objects.create(
                student=student,
                concept=self.concepts["rec"],
                note="I lose track of what happens after the call returns",
                flagged_at=self.days(-3),
            )

        for key, kind, notes, gain in [
            ("ptrs", "Re-teaching session", "Drew stack frames for x and *p and walked through address vs value.", 0.36),
            ("funcs", "Worked example", "Traced a call on the board and showed that the argument is a copy.", 0.2),
        ]:
            concept = self.concepts[key]
            intervention = Intervention.objects.create(
                concept=concept,
                teacher=self.teacher,
                intervention_type=kind,
                clarification_notes=notes,
                followup_open=True,
                index_before=analytics.concept_index(concept),
                created_at=self.days(-10),
            )
            questions = list(concept.questions.filter(is_followup=True))
            for student in students:
                # the demo student keeps the pointers follow-up open, so it can be shown live
                if student.username == "student_sita" and key == "ptrs":
                    continue
                self.answer(
                    student, concept, questions, chance(student, key, gain), followup=intervention, at=when(-8)
                )
                InterventionRating.objects.create(
                    intervention=intervention, student=student, stars=self.random.choice([3, 4, 4, 5, 5])
                )

        questions = list(self.midterm.questions.select_related("concept"))
        for student in students:
            attempt = ExamAttempt.objects.create(
                exam=self.midterm, student=student, started_at=self.days(-5.5), submitted_at=self.days(-5.48)
            )
            correct = 0
            for key, concept in self.concepts.items():
                asked = [q for q in questions if q.concept == concept]
                bonus = 0.25 if key == "ptrs" else 0.1
                result = self.answer(
                    student, concept, asked, chance(student, key, bonus), exam_attempt=attempt, level="MEDIUM", at=self.days(-5.48)
                )
                correct += result.answers.filter(is_correct=True).count()
            attempt.score = round(100 * correct / len(questions), 1)
            attempt.save(update_fields=["score"])
            Submission.objects.create(
                assignment=self.marked,
                student=student,
                text="total() adds every mark in a loop, average() divides by the count as a float, highest() keeps the largest seen so far.",
                submitted_at=self.days(-10),
                marks=self.random.randint(11, 19) if self.random.random() < 0.8 else None,
            )
            for week in range(6):
                AttendanceRecord.objects.create(
                    subject=self.subject,
                    student=student,
                    date=timezone.localdate(self.days(-7 * week - 1)),
                    present=self.random.random() < 0.88,
                )
