from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from courses.models import (
    AnswerOption,
    Concept,
    ConceptPrerequisite,
    ConceptScoreSnapshot,
    ConfusionFlag,
    DifficultyLevel,
    Enrolment,
    ImprovementRecord,
    Intervention,
    LectureMaterial,
    Misconception,
    Question,
    QuizAttempt,
    StudentGroup,
    Subject,
    TrendLabel,
)


class Command(BaseCommand):
    help = "Seed sample CS101 subject, concepts, prerequisites, questions, misconceptions, and attempts."

    def handle(self, *args, **options):
        User = get_user_model()

        teacher, _ = User.objects.get_or_create(
            username="cs101_teacher",
            defaults={"first_name": "Ramesh", "last_name": "Shrestha", "is_staff": True},
        )
        student1, _ = User.objects.get_or_create(
            username="student_aarav",
            defaults={"first_name": "Aarav", "last_name": "Maharjan"},
        )
        student2, _ = User.objects.get_or_create(
            username="student_sita",
            defaults={"first_name": "Sita", "last_name": "Tamang"},
        )

        subject, _ = Subject.objects.get_or_create(
            name="Introduction to Programming (CS101)",
            defaults={
                "code": "CS101",
                "description": "Core programming fundamentals, control flow, functions, and pointers.",
                "teacher": teacher,
            },
        )
        if not subject.code:
            subject.code = "CS101"
            subject.description = (
                "Core programming fundamentals, control flow, functions, and pointers."
            )
            subject.teacher = teacher
            subject.save()

        group_a, _ = StudentGroup.objects.get_or_create(
            subject=subject,
            name="Group A",
            defaults={"mentor": teacher},
        )

        for st in (student1, student2):
            Enrolment.objects.get_or_create(
                student=st,
                subject=subject,
                defaults={"group": group_a},
            )

        c_vars, _ = Concept.objects.get_or_create(
            subject=subject,
            name="Variables & Data Types",
            defaults={"description": "Primitive types, memory slots, and assignment.", "order": 1},
        )
        c_loops, _ = Concept.objects.get_or_create(
            subject=subject,
            name="Loops & Iteration",
            defaults={"description": "For/while loops, loop bounds, and termination.", "order": 2},
        )
        c_funcs, _ = Concept.objects.get_or_create(
            subject=subject,
            name="Functions & Scope",
            defaults={"description": "Parameters, return values, and local vs global scope.", "order": 3},
        )
        c_ptrs, _ = Concept.objects.get_or_create(
            subject=subject,
            name="Pointers & Memory",
            defaults={"description": "Addresses, dereferencing, and aliasing.", "order": 4},
        )

        ConceptPrerequisite.objects.get_or_create(concept=c_loops, requires=c_vars)
        ConceptPrerequisite.objects.get_or_create(concept=c_funcs, requires=c_loops)
        ConceptPrerequisite.objects.get_or_create(concept=c_ptrs, requires=c_funcs)

        LectureMaterial.objects.get_or_create(
            concept=c_ptrs,
            title="Week 7 - Pointers & Stack Frames Slides",
            defaults={"file_path": "slides/cs101_week7_pointers.pdf"},
        )

        misc_deref, _ = Misconception.objects.get_or_create(
            concept=c_ptrs,
            label="Confusing address-of (&) with dereference (*)",
            defaults={
                "description": "Students treat *p and &x as interchangeable without tracking memory indirection."
            },
        )
        misc_alias, _ = Misconception.objects.get_or_create(
            concept=c_ptrs,
            label="Assuming pointer reassignment copies pointee value",
            defaults={
                "description": "Students think changing what a pointer points to modifies the original variable."
            },
        )
        misc_scope, _ = Misconception.objects.get_or_create(
            concept=c_funcs,
            label="Assuming local variables persist outside function scope",
            defaults={
                "description": "Students expect changes to an unreturned local variable to update caller state."
            },
        )

        q1, _ = Question.objects.get_or_create(
            concept=c_ptrs,
            prompt="If int x = 10; int *p = &x;, what does *p evaluate to?",
            defaults={"difficulty": DifficultyLevel.EASY},
        )
        if not q1.options.exists():
            AnswerOption.objects.create(question=q1, text="10", is_correct=True)
            AnswerOption.objects.create(
                question=q1,
                text="The memory address of x",
                is_correct=False,
                misconception=misc_deref,
            )
            AnswerOption.objects.create(
                question=q1,
                text="0 (null)",
                is_correct=False,
                misconception=misc_alias,
            )

        q2, _ = Question.objects.get_or_create(
            concept=c_funcs,
            prompt="What happens if a function modifies a local variable n without returning it?",
            defaults={"difficulty": DifficultyLevel.MEDIUM},
        )
        if not q2.options.exists():
            AnswerOption.objects.create(
                question=q2,
                text="The caller's variable remains unchanged unless passed/returned properly",
                is_correct=True,
            )
            AnswerOption.objects.create(
                question=q2,
                text="The caller's variable is automatically updated",
                is_correct=False,
                misconception=misc_scope,
            )

        QuizAttempt.objects.get_or_create(
            student=student1,
            concept=c_ptrs,
            difficulty=DifficultyLevel.EASY,
            is_post_intervention=False,
            defaults={"score": 33.3},
        )
        QuizAttempt.objects.get_or_create(
            student=student1,
            concept=c_ptrs,
            difficulty=DifficultyLevel.EASY,
            is_post_intervention=True,
            defaults={"score": 75.0},
        )

        ConceptScoreSnapshot.objects.get_or_create(
            student=student1,
            concept=c_vars,
            defaults={
                "score": 85.0,
                "recommended_difficulty": DifficultyLevel.HARD,
                "trend": TrendLabel.IMPROVING,
            },
        )
        ConceptScoreSnapshot.objects.get_or_create(
            student=student1,
            concept=c_ptrs,
            defaults={
                "score": 75.0,
                "recommended_difficulty": DifficultyLevel.MEDIUM,
                "trend": TrendLabel.IMPROVING,
            },
        )

        ConfusionFlag.objects.get_or_create(
            student=student2,
            concept=c_ptrs,
            defaults={"note": "Struggling with *p vs &x during lab trace", "resolved": False},
        )

        intervention, _ = Intervention.objects.get_or_create(
            concept=c_ptrs,
            teacher=teacher,
            intervention_type="Walkthrough & Follow-Up Quiz",
            defaults={
                "clarification_notes": "Drew stack frames for x and *p and walked through address vs value."
            },
        )

        ImprovementRecord.objects.get_or_create(
            intervention=intervention,
            student=student1,
            defaults={"before_score": 33.3, "after_score": 75.0},
        )

        self.stdout.write(self.style.SUCCESS("Seeded CS101 sample data successfully."))
