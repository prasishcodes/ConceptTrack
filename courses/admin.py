from django.contrib import admin
from .models import Subject, StudentGroup, Enrolment, Concept, ConceptPrerequisite, LectureMaterial


class PrerequisiteInline(admin.TabularInline):
    model = ConceptPrerequisite
    fk_name = "concept"
    extra = 1


@admin.register(Concept)
class ConceptAdmin(admin.ModelAdmin):
    list_display = ("name", "subject")
    list_filter = ("subject",)
    inlines = [PrerequisiteInline]


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "teacher")


@admin.register(Enrolment)
class EnrolmentAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "group")
    list_filter = ("subject",)


admin.site.register(StudentGroup)
admin.site.register(LectureMaterial)