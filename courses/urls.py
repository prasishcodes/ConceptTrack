from django.urls import path

from . import views, views_student, views_teacher

app_name = "courses"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("dashboard/", views.dashboard_view, name="dashboard"),
    path("announcements/", views.announcements, name="announcements"),
    path("materials/<int:material_id>/file/", views.material_file, name="material_file"),
    path("submissions/<int:submission_id>/file/", views.submission_file, name="submission_file"),
    path("concepts/<int:concept_id>/history/", views.concept_history, name="concept_history"),
    path("messages/", views.inbox, name="inbox"),
    path("messages/<int:subject_id>/<int:user_id>/", views.conversation, name="conversation"),
    path("appointments/", views.appointments, name="appointments"),
    path("appointments/<int:appointment_id>/", views.appointment_update, name="appointment_update"),
    # Students
    path("concepts/<int:concept_id>/", views_student.concept_detail, name="student_concept_detail"),
    path("concepts/<int:concept_id>/quiz/", views_student.quiz, name="quiz"),
    path("concepts/<int:concept_id>/assistant/", views_student.assistant_view, name="assistant"),
    path("assistant/<int:exchange_id>/rate/", views_student.rate_answer, name="rate_answer"),
    path("followup/<int:intervention_id>/", views_student.followup_quiz, name="followup_quiz"),
    path("interventions/<int:intervention_id>/rate/", views_student.rate_intervention, name="rate_intervention"),
    path("attempts/<int:attempt_id>/", views_student.quiz_result, name="quiz_result"),
    path("slides/<int:material_id>/", views_student.slides, name="slides"),
    path("slides/<int:material_id>/progress/", views_student.video_progress, name="video_progress"),
    path("exams/", views_student.exams, name="exams"),
    path("exams/<int:exam_id>/", views_student.exam_take, name="exam_take"),
    path("exams/<int:exam_id>/result/", views_student.exam_result, name="exam_result"),
    path("assignments/", views_student.assignments, name="assignments"),
    path("assignments/<int:assignment_id>/", views_student.assignment_detail, name="assignment_detail"),
    path("record/", views_student.record, name="record"),
    # Teachers and administrators
    path("teacher/confusion-map/", views_teacher.confusion_map, name="teacher_confusion_map"),
    path("teacher/concepts/<int:concept_id>/", views_teacher.concept_report, name="concept_report"),
    path("teacher/students/", views_teacher.students, name="students"),
    path("teacher/students/<int:subject_id>/<int:student_id>/", views_teacher.student_record, name="student_record"),
    path("teacher/attendance/", views_teacher.attendance, name="attendance"),
    path("teacher/effects/", views_teacher.effects_report, name="effects_report"),
    path("teacher/assignments/<int:pk>/", views_teacher.grade_assignment, name="grade_assignment"),
    path("teacher/exams/<int:pk>/", views_teacher.exam_overview, name="exam_overview"),
    path("manage/<slug:kind>/", views_teacher.manage, name="manage"),
    path("manage/<slug:kind>/new/", views_teacher.manage_edit, name="manage_new"),
    path("manage/<slug:kind>/<int:pk>/", views_teacher.manage_edit, name="manage_edit"),
    path("manage/<slug:kind>/<int:pk>/delete/", views_teacher.manage_delete, name="manage_delete"),
]
