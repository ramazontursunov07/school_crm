from django.urls import path

from . import registry_views as r
from . import views as v

O = "organizations/<int:org_id>/school/"

urlpatterns = [
    path(O + "settings/", v.SettingsView.as_view(), name="school-settings"),
    path(O + "settings/presets/", v.PresetsView.as_view(), name="school-presets"),
    path(O + "years/", v.YearListCreateView.as_view(), name="school-year-list"),
    path(O + "years/<int:pk>/", v.YearDetailView.as_view(), name="school-year-detail"),
    path(O + "years/<int:pk>/set-current/", v.YearSetCurrentView.as_view(), name="school-year-current"),
    path(O + "years/<int:pk>/terms/", v.TermListCreateView.as_view(), name="school-term-list"),
    path(O + "years/<int:pk>/terms/generate/", v.TermGenerateView.as_view(), name="school-term-generate"),
    path(O + "terms/<int:pk>/", v.TermDetailView.as_view(), name="school-term-detail"),
    path(O + "levels/", v.LevelListCreateView.as_view(), name="school-level-list"),
    path(O + "levels/<int:pk>/", v.LevelDetailView.as_view(), name="school-level-detail"),
    path(O + "classes/", v.ClassListCreateView.as_view(), name="school-class-list"),
    path(O + "classes/<int:pk>/", v.ClassDetailView.as_view(), name="school-class-detail"),
    path(O + "subjects/", v.SubjectListCreateView.as_view(), name="school-subject-list"),
    path(O + "subjects/<int:pk>/", v.SubjectDetailView.as_view(), name="school-subject-detail"),
    path(O + "levels/<int:pk>/curriculum/", v.CurriculumListCreateView.as_view(), name="school-curriculum-list"),
    path(O + "curriculum/<int:pk>/", v.CurriculumDetailView.as_view(), name="school-curriculum-detail"),
    path(O + "classes/<int:pk>/assignments/", v.ClassAssignmentListCreateView.as_view(), name="school-class-assignments"),
    path(O + "classes/<int:pk>/plan/", v.ClassPlanView.as_view(), name="school-class-plan"),
    path(O + "assignments/", v.AssignmentListView.as_view(), name="school-assignment-list"),
    path(O + "assignments/<int:pk>/", v.AssignmentDetailView.as_view(), name="school-assignment-detail"),
    path(O + "teachers/load/", v.TeacherLoadView.as_view(), name="school-teacher-load"),
    path(O + "classes/<int:pk>/students/", r.ClassStudentsView.as_view(), name="school-class-students"),
    path(O + "students/", r.StudentListCreateView.as_view(), name="school-student-list"),
    path(O + "students/<int:pk>/", r.StudentDetailView.as_view(), name="school-student-detail"),
    path(O + "students/<int:pk>/guardians/", r.StudentGuardianCreateView.as_view(), name="school-student-guardians"),
    path(O + "students/<int:pk>/guardians/<int:guardian_id>/", r.StudentGuardianDeleteView.as_view(),
         name="school-student-guardian-delete"),
    path(O + "students/<int:pk>/enroll/", r.StudentEnrollView.as_view(), name="school-student-enroll"),
    path(O + "students/<int:pk>/transfer/", r.StudentTransferView.as_view(), name="school-student-transfer"),
    path(O + "students/<int:pk>/enrollments/", r.StudentEnrollmentsView.as_view(), name="school-student-enrollments"),
    path(O + "admissions/", r.AdmissionListCreateView.as_view(), name="school-admission-list"),
    path(O + "admissions/<int:pk>/", r.AdmissionDetailView.as_view(), name="school-admission-detail"),
    path(O + "admissions/<int:pk>/status/", r.AdmissionStatusView.as_view(), name="school-admission-status"),
    path(O + "admissions/<int:pk>/enroll/", r.AdmissionEnrollView.as_view(), name="school-admission-enroll"),
]
