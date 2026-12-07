from django.urls import path

from . import views as v

O = "organizations/<int:org_id>/"

urlpatterns = [
    path(O + "students/", v.StudentListCreateView.as_view(), name="student-list"),
    path(O + "students/<int:pk>/", v.StudentDetailView.as_view(), name="student-detail"),
    path(O + "students/<int:pk>/guardians/", v.StudentGuardianListView.as_view(), name="student-guardian-link"),
    path(O + "students/<int:pk>/guardians/<int:guardian_id>/", v.StudentGuardianDetailView.as_view(), name="student-guardian-unlink"),
    path(O + "guardians/", v.GuardianListCreateView.as_view(), name="guardian-list"),
    path(O + "guardians/<int:pk>/", v.GuardianDetailView.as_view(), name="guardian-detail"),
    path(O + "leads/", v.LeadListCreateView.as_view(), name="lead-list"),
    path(O + "leads/<int:pk>/", v.LeadDetailView.as_view(), name="lead-detail"),
    path(O + "leads/<int:pk>/convert/", v.LeadConvertView.as_view(), name="lead-convert"),
    path(O + "students/<int:pk>/enrollments/", v.StudentEnrollmentListView.as_view(), name="student-enrollments"),
    path(O + "courses/", v.CourseListCreateView.as_view(), name="course-list"),
    path(O + "courses/<int:pk>/", v.CourseDetailView.as_view(), name="course-detail"),
    path(O + "groups/", v.GroupListCreateView.as_view(), name="group-list"),
    path(O + "groups/<int:pk>/", v.GroupDetailView.as_view(), name="group-detail"),
    path(O + "groups/<int:pk>/enrollments/", v.GroupEnrollmentListView.as_view(), name="group-enrollments"),
    path(O + "groups/<int:pk>/enrollments/<int:enrollment_id>/leave/", v.EnrollmentLeaveView.as_view(), name="enrollment-leave"),
    path(O + "applications/<int:pk>/to-lead/", v.ApplicationToLeadView.as_view(), name="application-to-lead"),
]
