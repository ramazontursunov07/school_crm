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
    path(O + "applications/<int:pk>/to-lead/", v.ApplicationToLeadView.as_view(), name="application-to-lead"),
]
