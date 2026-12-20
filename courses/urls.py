from django.urls import path
from . import views

app_name = "courses"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("dashboard/", views.dashboard_view, name="dashboard"),
    path("concepts/<int:concept_id>/", views.student_concept_detail, name="student_concept_detail"),
    path("teacher/confusion-map/", views.teacher_confusion_map, name="teacher_confusion_map"),
]
