import json
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import analytics, assistant
from .models import (
    AnswerOption,
    Appointment,
    Assignment,
    AssistantExchange,
    Concept,
    ConceptPrerequisite,
    ConceptScoreSnapshot,
    ConfusionFlag,
    Enrolment,
    Exam,
    ExamAttempt,
    ImprovementRecord,
    Intervention,
    LectureMaterial,
    Message,
    Misconception,
    Question,
    QuizAttempt,
    StudentGroup,
    Subject,
    Submission,
)

User = get_user_model()


class IndexTests(SimpleTestCase):
    def test_bands_match_the_proposal(self):
        self.assertEqual([analytics.band(v) for v in (0, 40, 41, 60, 61, 100)],
                         ["high", "high", "moderate", "moderate", "low", "low"])  # fmt: skip

    def test_index_rises_with_errors_students_and_flags(self):
        base = analytics.confusion_index(5, 10, 0.2, 0)
        self.assertGreater(analytics.confusion_index(8, 10, 0.2, 0), base)
        self.assertGreater(analytics.confusion_index(5, 10, 0.6, 0), base)
        self.assertGreater(analytics.confusion_index(5, 10, 0.2, 0.5), base)

    def test_few_answers_are_less_certain_than_many(self):
        self.assertLess(analytics.confusion_index(2, 2, 1, 0), analytics.confusion_index(8, 8, 1, 0))


class CourseCase(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user("teacher", role="teacher")
        self.other_teacher = User.objects.create_user("other", role="teacher")
        self.admin = User.objects.create_user("boss", role="admin")
        self.student = User.objects.create_user("student")
        self.peer = User.objects.create_user("peer")
        self.outsider = User.objects.create_user("outsider")
        self.subject = Subject.objects.create(name="CS101", teacher=self.teacher)
        for s in (self.student, self.peer):
            Enrolment.objects.create(student=s, subject=self.subject)
        self.base = Concept.objects.create(subject=self.subject, name="Variables", order=1)
        self.concept = Concept.objects.create(subject=self.subject, name="Pointers", order=2)
        ConceptPrerequisite.objects.create(concept=self.concept, requires=self.base)
        self.misconception = Misconception.objects.create(concept=self.concept, label="Mixes & and *")
        self.easy = [self.question() for _ in range(3)]
        self.medium = [self.question(difficulty="MEDIUM") for _ in range(3)]
        self.followup = [self.question(is_followup=True) for _ in range(2)]
        self.bank = [self.question(is_exam_bank=True), self.question(self.base, is_exam_bank=True)]

    def question(self, concept=None, **kwargs):
        q = Question.objects.create(concept=concept or self.concept, prompt="?", **kwargs)
        AnswerOption.objects.create(question=q, text="right", is_correct=True)
        AnswerOption.objects.create(
            question=q, text="wrong", misconception=None if concept else self.misconception
        )
        return q

    def picks(self, questions, correct):
        """The first `correct` questions answered right, the rest wrong."""
        return {q.pk: q.options.get(is_correct=i < correct).pk for i, q in enumerate(questions)}

    def attempt(self, correct, student=None, questions=None, level="EASY", **kwargs):
        questions = questions or self.easy
        return analytics.record_attempt(
            student or self.student, self.concept, questions, self.picks(questions, correct), level, **kwargs
        )

    def form(self, questions, correct):
        return {f"question_{pk}": option for pk, option in self.picks(questions, correct).items()}

    def url(self, name, *args):
        return reverse(f"courses:{name}", args=args)


class ScoringTests(CourseCase):
    def test_score_is_the_share_of_correct_answers(self):
        self.assertEqual(self.attempt(2).score, 66.7)

    def test_an_option_of_another_question_is_not_accepted(self):
        stolen = {q.pk: self.easy[0].options.get(is_correct=True).pk for q in self.easy}
        attempt = analytics.record_attempt(self.student, self.concept, self.easy, stolen, "EASY")
        self.assertEqual(attempt.score, 33.3)

    def test_level_rises_one_step_and_only_after_a_streak(self):
        self.attempt(2)
        self.assertEqual(analytics.recommended_level(self.student, self.concept), "EASY")
        self.attempt(3)
        self.assertEqual(analytics.recommended_level(self.student, self.concept), "MEDIUM")

    def test_recurring_misconception_steps_the_level_back(self):
        self.attempt(3)
        self.attempt(1, questions=self.medium, level="MEDIUM")
        self.assertEqual(analytics.recurring_misconceptions(self.student, self.concept), [(self.misconception, 2)])
        self.assertEqual(analytics.recommended_level(self.student, self.concept), "EASY")

    def test_practising_below_the_recommended_level_does_not_move_it(self):
        self.attempt(3)
        self.attempt(3)
        self.assertEqual(analytics.recommended_level(self.student, self.concept), "MEDIUM")

    def test_trend(self):
        self.assertEqual(analytics.trend_for(80, []), "STABLE")
        self.assertEqual(analytics.trend_for(80, [50, 60]), "IMPROVING")
        self.assertEqual(analytics.trend_for(40, [50, 60]), "DECLINING")

    def test_confusion_map_ranks_weak_concepts_and_leaves_empty_ones_last(self):
        self.attempt(0)
        self.attempt(0, student=self.peer)
        rows = analytics.confusion_map(self.subject)
        self.assertEqual([r["concept"] for r in rows], [self.concept, self.base])
        self.assertEqual((rows[0]["band"], rows[1]["index"]), ("high", None))
        self.assertTrue(rows[0]["misconceptions"][0]["widespread"])

    def test_students_outside_the_class_do_not_count(self):
        self.attempt(0, student=self.outsider)
        self.assertIsNone(analytics.confusion_map(self.subject)[0]["index"])

    def test_a_weak_concept_puts_everything_after_it_at_risk(self):
        third = Concept.objects.create(subject=self.subject, name="Pointer arithmetic", order=3)
        ConceptPrerequisite.objects.create(concept=third, requires=self.concept)
        nodes = analytics.progress_map(self.subject, {self.base.pk: 30})["nodes"]
        self.assertEqual([n["at_risk"] for n in nodes], [[], ["Variables"], ["Variables"]])
        self.assertEqual(len({n["x"] for n in nodes}), 3)

    def test_circular_prerequisites_are_detected(self):
        self.assertTrue(self.base.would_cycle(self.concept))
        self.assertFalse(self.concept.would_cycle(self.base))


class InterventionTests(CourseCase):
    def intervene(self, **kwargs):
        self.client.force_login(self.teacher)
        data = {"concept": self.concept.pk, "intervention_type": "Worked example", "clarification_notes": "x",
                "followup_open": "on", "resolve_flags": "on"} | kwargs  # fmt: skip
        return self.client.post(self.url("teacher_confusion_map"), data)

    def test_before_and_after_loop(self):
        ConfusionFlag.objects.create(student=self.student, concept=self.concept)
        self.attempt(1, at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.intervene().status_code, 302)
        intervention = Intervention.objects.get()
        self.assertGreater(intervention.index_before, 50)
        self.assertFalse(ConfusionFlag.objects.filter(resolved=False).exists())
        self.assertEqual(analytics.pending_followups(self.peer), [])  # no score from before

        self.client.force_login(self.student)
        url = self.url("followup_quiz", intervention.pk)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, self.form(self.followup, 2))
        record = ImprovementRecord.objects.get()
        self.assertEqual((record.before_score, record.after_score), (33.3, 100))
        self.client.post(url, self.form(self.followup, 0))
        self.assertEqual(ImprovementRecord.objects.count(), 1)

        today = timezone.localdate()
        row = analytics.effects_report(self.subject, today, today)["rows"][0]
        self.assertEqual((row["measured"], row["improved"], round(row["gain"], 1)), (1, 100, 66.7))
        self.client.force_login(self.teacher)
        csv = self.client.get(self.url("effects_report"), {"format": "csv"}).content.decode()
        self.assertIn("Pointers,Worked example x1,2,1,33.3,100.0,66.7", csv)

    def test_new_followup_closes_the_earlier_one(self):
        self.intervene()
        self.intervene()
        self.assertEqual(Intervention.objects.filter(followup_open=True).count(), 1)

    def test_followup_needs_questions(self):
        self.assertContains(self.intervene(concept=self.base.pk), "has no follow-up questions yet")


class AccessTests(CourseCase):
    def test_role_pages_are_closed_to_others(self):
        for user, name, args in [
            (self.student, "teacher_confusion_map", []),
            (self.student, "manage", ["questions"]),
            (self.teacher, "quiz", [self.concept.pk]),
        ]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url(name, *args)).status_code, 403, name)

    def test_other_subjects_are_invisible(self):
        self.client.force_login(self.outsider)
        for name in ("student_concept_detail", "quiz", "assistant", "concept_history"):
            self.assertEqual(self.client.get(self.url(name, self.concept.pk)).status_code, 404, name)
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.get(self.url("concept_report", self.concept.pk)).status_code, 404)
        edit = self.url("manage_edit", "questions", self.easy[0].pk)
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.assertEqual(self.client.get(edit + f"?subject={self.subject.pk}").status_code, 404)
        self.client.post(self.url("manage_delete", "questions", self.easy[0].pk) + f"?subject={self.subject.pk}")
        self.assertTrue(Question.objects.filter(pk=self.easy[0].pk).exists())

    def test_mentor_sees_results_but_cannot_edit_content(self):
        StudentGroup.objects.create(subject=self.subject, name="A", mentor=self.other_teacher)
        self.client.force_login(self.other_teacher)
        self.assertEqual(self.client.get(self.url("concept_report", self.concept.pk)).status_code, 200)
        self.assertEqual(self.client.get(self.url("manage_edit", "concepts", self.concept.pk)).status_code, 404)

    def test_administration_is_for_administrators(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url("manage", "enrolments")).status_code, 404)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url("manage", "enrolments")).status_code, 200)
        self.client.post(self.url("manage_edit", "subjects", self.subject.pk),
                         {"name": "CS101", "teacher": self.other_teacher.pk})  # fmt: skip
        self.subject.refresh_from_db()
        self.assertEqual(self.subject.teacher, self.other_teacher)

    def test_guardian_sees_no_concept_detail(self):
        guardian = User.objects.create_user("guardian", role="guardian")
        guardian.guardian_links.create(student=self.student)
        self.attempt(2)
        self.client.force_login(guardian)
        page = self.client.get(self.url("dashboard"))
        self.assertContains(page, "67%")
        self.assertNotContains(page, "Pointers")
        self.assertEqual(self.client.get(self.url("concept_history", self.concept.pk)).status_code, 403)
        with override_settings(GUARDIAN_PORTAL=False):
            self.assertEqual(self.client.get(self.url("dashboard")).status_code, 403)


class QuizTests(CourseCase):
    def test_quiz_hides_reserved_questions_and_caps_the_level(self):
        self.client.force_login(self.student)
        page = self.client.get(self.url("quiz", self.concept.pk), {"difficulty": "HARD"})
        self.assertEqual({q.pk for q in page.context["questions"]}, {q.pk for q in self.easy})
        response = self.client.post(self.url("quiz", self.concept.pk), self.form(self.easy, 1))
        self.assertContains(self.client.get(response.url), "1 of 3 correct")

    def test_slide_prompt_is_logged(self):
        material = LectureMaterial.objects.create(concept=self.concept, title="Slides")
        self.client.force_login(self.student)
        response = self.client.post(self.url("slides", material.pk), {"action": "TAKEN"})
        self.assertRedirects(response, self.url("quiz", self.concept.pk))
        self.client.post(self.url("slides", material.pk), {"action": "SKIPPED"})
        self.assertEqual(self.student.slide_prompt_logs.count(), 2)

    def test_exam_scores_by_concept_and_only_once(self):
        now = timezone.now()
        exam = Exam.objects.create(subject=self.subject, title="Final", opens_at=now - timedelta(hours=1),
                                   closes_at=now + timedelta(hours=1))  # fmt: skip
        exam.questions.set(self.bank)
        self.client.force_login(self.student)
        url = self.url("exam_take", exam.pk)
        self.client.post(url, {"action": "start"})
        self.assertIn("exam", assistant_lock(self.client, self.url("assistant", self.concept.pk)))
        answers = self.form(self.bank, 1)
        self.client.post(url, answers)
        self.client.post(url, self.form(self.bank, 2))
        attempt = ExamAttempt.objects.get()
        self.assertEqual(attempt.score, 50)
        self.assertEqual(QuizAttempt.objects.filter(exam_attempt=attempt).count(), 2)
        self.assertEqual(analytics.student_scores(self.student, [self.concept, self.base]),
                         {self.concept.pk: 100, self.base.pk: 0})  # fmt: skip
        self.assertContains(self.client.get(self.url("exam_result", exam.pk)), "Answers appear once the exam closes")

    def test_closed_exam_cannot_be_started(self):
        now = timezone.now()
        exam = Exam.objects.create(subject=self.subject, title="Old", opens_at=now - timedelta(days=2),
                                   closes_at=now - timedelta(days=1))  # fmt: skip
        self.client.force_login(self.student)
        self.client.post(self.url("exam_take", exam.pk), {"action": "start"})
        self.assertFalse(ExamAttempt.objects.exists())


def assistant_lock(client, url):
    return client.get(url).context["locked"]


class AssistantTests(CourseCase):
    def reply(self, body):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(body).encode()
        return mock.patch("urllib.request.urlopen", return_value=response)

    def test_locked_while_a_quiz_is_open(self):
        self.client.force_login(self.student)
        url = self.url("assistant", self.concept.pk)
        self.assertEqual(assistant_lock(self.client, url), "")
        self.client.get(self.url("quiz", self.concept.pk))
        self.assertIn("quiz", assistant_lock(self.client, url))
        with mock.patch("courses.assistant.ask") as ask:
            self.client.post(url, {"question": "help"})
            ask.assert_not_called()
        self.client.post(self.url("quiz", self.concept.pk), {"action": "leave"})
        self.assertEqual(assistant_lock(self.client, url), "")

    @override_settings(ANTHROPIC_API_KEY="test")
    def test_answer_is_stored_and_rated(self):
        self.attempt(1)
        self.client.force_login(self.student)
        body = {"content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "Try drawing it"}],
                "stop_reason": "end_turn"}  # fmt: skip
        with self.reply(body) as call:
            self.client.post(self.url("assistant", self.concept.pk), {"question": "What is *p?"})
        sent = json.loads(call.call_args.args[0].data)
        self.assertIn("Mixes & and *", sent["system"])
        self.assertNotIn(self.student.username + "\n", sent["system"])
        exchange = AssistantExchange.objects.get()
        self.assertEqual(exchange.answer, "Try drawing it")
        self.client.post(self.url("rate_answer", exchange.pk), {"stars": "2", "comment": "vague"})
        exchange.refresh_from_db()
        self.assertEqual((exchange.stars, exchange.comment), (2, "vague"))

    @override_settings(ANTHROPIC_API_KEY="test")
    def test_failures_keep_the_question(self):
        self.client.force_login(self.student)
        with mock.patch("urllib.request.urlopen", side_effect=OSError), self.assertLogs("courses.assistant"):
            page = self.client.post(self.url("assistant", self.concept.pk), {"question": "What is *p?"})
        self.assertContains(page, "could not be reached")
        self.assertContains(page, "What is *p?")


class CourseworkTests(CourseCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        override = override_settings(MEDIA_ROOT=folder)
        override.enable()
        self.addCleanup(override.disable)

    def test_submission_is_private_and_graded(self):
        task = Assignment.objects.create(subject=self.subject, title="Lab", description="x", max_marks=20,
                                         due_at=timezone.now() + timedelta(days=1))  # fmt: skip
        self.client.force_login(self.student)
        url = self.url("assignment_detail", task.pk)
        self.client.post(url, {"file": SimpleUploadedFile("run.html", b"<script>")})
        self.assertFalse(Submission.objects.exists())
        self.client.post(url, {"file": SimpleUploadedFile("lab.c", b"int main;")})
        submission = Submission.objects.get()
        file_url = self.url("submission_file", submission.pk)
        self.assertEqual(self.client.get(file_url).status_code, 200)
        for user, status in [(self.peer, 404), (self.other_teacher, 404), (self.teacher, 200)]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(file_url).status_code, status, user)

        grade = self.url("grade_assignment", task.pk)
        prefix = f"s{submission.pk}"
        self.client.post(grade, {"submission": submission.pk, f"{prefix}-marks": "25"})
        submission.refresh_from_db()
        self.assertIsNone(submission.marks)
        self.client.post(grade, {"submission": submission.pk, f"{prefix}-marks": "15"})
        self.assertEqual(analytics.subject_record(self.student, self.subject)["overall"], 75)

    def test_late_submission_is_refused(self):
        task = Assignment.objects.create(subject=self.subject, title="Lab", description="x",
                                         due_at=timezone.now() - timedelta(minutes=1))  # fmt: skip
        self.client.force_login(self.student)
        self.client.post(self.url("assignment_detail", task.pk), {"text": "late"})
        self.assertFalse(Submission.objects.exists())

    def test_files_support_seeking(self):
        material = LectureMaterial.objects.create(
            concept=self.concept, title="Video", uploaded_file=SimpleUploadedFile("v.mp4", b"0123456789")
        )
        self.client.force_login(self.student)
        url = self.url("material_file", material.pk)
        part = self.client.get(url, headers={"Range": "bytes=2-4"})
        self.assertEqual((part.status_code, b"".join(part.streaming_content)), (206, b"234"))
        self.assertEqual(part["Content-Range"], "bytes 2-4/10")
        self.assertEqual(self.client.get(url, headers={"Range": "bytes=20-"}).status_code, 416)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_mentor_receives_messages_and_appointments(self):
        group = StudentGroup.objects.create(subject=self.subject, name="A", mentor=self.other_teacher)
        Enrolment.objects.filter(student=self.student).update(group=group)
        ConfusionFlag.objects.create(student=self.student, concept=self.concept, note="*p")
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url("conversation", self.subject.pk, self.teacher.pk)).status_code, 404)
        self.client.post(self.url("conversation", self.subject.pk, self.other_teacher.pk), {"body": "Help"})
        self.assertEqual(Message.objects.get().recipient, self.other_teacher)

        form = self.client.get(self.url("appointments")).context["form"]
        self.assertEqual(form.initial, {"concept": self.concept.pk, "note": "*p"})
        when = timezone.localtime() + timedelta(days=1)
        self.client.post(self.url("appointments"), {"concept": self.concept.pk, "starts_at": f"{when:%Y-%m-%dT%H:%M}"})
        appointment = Appointment.objects.get()
        self.assertEqual(appointment.teacher, self.other_teacher)

        self.client.force_login(self.other_teacher)
        update = self.url("appointment_update", appointment.pk)
        self.client.post(update, {"status": "CONFIRMED"})
        self.client.post(update, {"status": "COMPLETED"})
        self.assertEqual(Intervention.objects.get().intervention_type, "Appointment")

        clash = Appointment.objects.create(student=self.peer, teacher=self.teacher, concept=self.concept,
                                           starts_at=when, status="CONFIRMED")  # fmt: skip
        self.client.force_login(self.peer)
        page = self.client.post(self.url("appointments"),
                                {"concept": self.concept.pk, "starts_at": f"{clash.starts_at:%Y-%m-%dT%H:%M}"})  # fmt: skip
        self.assertContains(page, "already booked")


class ManageTests(CourseCase):
    def options(self, *correct):
        data = {"concept": self.concept.pk, "prompt": "New?", "difficulty": "EASY",
                "options-TOTAL_FORMS": 3, "options-INITIAL_FORMS": 0}  # fmt: skip
        for i in range(3):
            data[f"options-{i}-text"] = f"option {i}"
            if i in correct:
                data[f"options-{i}-is_correct"] = "on"
        return data

    def test_question_needs_exactly_one_correct_option(self):
        self.client.force_login(self.teacher)
        url = self.url("manage_new", "questions")
        self.assertContains(self.client.post(url, self.options()), "exactly one option")
        self.assertContains(self.client.post(url, self.options(0, 1)), "exactly one option")
        self.assertFalse(Question.objects.filter(prompt="New?").exists())
        self.assertEqual(self.client.post(url, self.options(1)).status_code, 302)
        self.assertEqual(Question.objects.get(prompt="New?").options.count(), 3)

    def test_concept_form_saves_links_and_refuses_cycles_and_duplicates(self):
        self.client.force_login(self.teacher)
        new = self.url("manage_new", "concepts")
        data = {"name": "Arrays", "order": 3, "prerequisites": [self.base.pk]}
        self.assertEqual(self.client.post(new, data).status_code, 302)
        self.assertEqual(list(Concept.objects.get(name="Arrays").prerequisites.all()), [self.base])
        self.assertEqual(self.client.post(new, data).status_code, 200)
        edit = self.url("manage_edit", "concepts", self.base.pk)
        page = self.client.post(edit, {"name": "Variables", "order": 1, "prerequisites": [self.concept.pk]})
        self.assertContains(page, "already depends on this concept")


class DemoTests(TestCase):
    """Seeds the demo course twice, then opens every page as every role."""

    def test_every_page_renders(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        with override_settings(MEDIA_ROOT=folder, DEBUG=True):
            call_command("seed_cs101", stdout=mock.Mock())
            snapshots = ConceptScoreSnapshot.objects.count()
            call_command("seed_cs101", stdout=mock.Mock())
            self.assertEqual(ConceptScoreSnapshot.objects.count(), snapshots)
        subject = Subject.objects.get()
        concept = subject.concepts.get(name="Pointers & Memory")
        sita = User.objects.get(username="student_sita")
        exams = {e.title[:3]: e.pk for e in subject.exams.all()}
        manage = ["concepts", "materials", "misconceptions", "questions", "announcements", "assignments", "exams"]
        admin_only = ["subjects", "groups", "enrolments", "guardians"]
        shared = [("dashboard", []), ("announcements", []), ("concept_history", [concept.pk])]
        staff = shared + [
            ("teacher_confusion_map", []), ("concept_report", [concept.pk]), ("students", []), ("attendance", []),
            ("student_record", [subject.pk, sita.pk]), ("effects_report", []), ("exam_overview", [exams["Mid"]]),
            ("grade_assignment", [subject.assignments.last().pk]),
        ]  # fmt: skip
        for kind in manage:
            staff.append(("manage", [kind]))
            staff.append(("manage_new", [kind]))
        for kind, model in [("concepts", Concept), ("questions", Question), ("exams", Exam), ("materials", LectureMaterial)]:
            staff.append(("manage_edit", [kind, model.objects.first().pk]))
        followup = analytics.pending_followups(sita)[0]
        pages = {
            "student_sita": shared + [
                ("student_concept_detail", [concept.pk]), ("quiz", [concept.pk]), ("assistant", [concept.pk]),
                ("followup_quiz", [followup.pk]), ("quiz_result", [sita.quiz_attempts.filter(exam_attempt=None).first().pk]),
                ("slides", [concept.materials.first().pk]), ("material_file", [concept.materials.first().pk]),
                ("exams", []), ("exam_take", [exams["End"]]), ("exam_result", [exams["Mid"]]), ("assignments", []),
                ("assignment_detail", [subject.assignments.first().pk]), ("inbox", []), ("appointments", []),
                ("conversation", [subject.pk, subject.teacher.pk]), ("record", []),
            ],
            "cs101_teacher": staff + [("inbox", []), ("appointments", []), ("conversation", [subject.pk, sita.pk])],
            "boss": staff + [("manage", [k]) for k in admin_only] + [("manage_new", [k]) for k in admin_only],
            "guardian_demo": [("dashboard", [])],
        }  # fmt: skip
        User.objects.create_user("boss", role="admin")
        with override_settings(MEDIA_ROOT=folder):
            for username, visits in pages.items():
                self.client.force_login(User.objects.get(username=username))
                for name, args in visits:
                    with self.subTest(user=username, page=name, args=args):

                        response = self.client.get(reverse(f"courses:{name}", args=args))
                        self.assertEqual(response.status_code, 200)
                        if name == "material_file":
                            self.assertTrue(b"".join(response.streaming_content).startswith(b"%PDF"))
        self.client.logout()
        for name in ("courses:home", "login"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.get(reverse("courses:dashboard")).status_code, 302)
