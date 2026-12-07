from django.urls import path

from . import schedule_views as sv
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
    path(O + "rooms/", sv.RoomListCreateView.as_view(), name="room-list"),
    path(O + "rooms/<int:pk>/", sv.RoomDetailView.as_view(), name="room-detail"),
    path(O + "groups/<int:pk>/slots/", sv.SlotListCreateView.as_view(), name="slot-list"),
    path(O + "groups/<int:pk>/slots/<int:slot_id>/", sv.SlotDetailView.as_view(), name="slot-detail"),
    path(O + "groups/<int:pk>/lessons/generate/", sv.GenerateLessonsView.as_view(), name="lesson-generate"),
    path(O + "groups/<int:pk>/attendance-summary/", sv.GroupAttendanceSummaryView.as_view(), name="group-attendance-summary"),
    path(O + "students/<int:pk>/attendance-summary/", sv.StudentAttendanceSummaryView.as_view(), name="student-attendance-summary"),
    path(O + "lessons/", sv.LessonListCreateView.as_view(), name="lesson-list"),
    path(O + "lessons/<int:pk>/", sv.LessonDetailView.as_view(), name="lesson-detail"),
    path(O + "lessons/<int:pk>/cancel/", sv.LessonCancelView.as_view(), name="lesson-cancel"),
    path(O + "lessons/<int:pk>/attendance/", sv.LessonAttendanceView.as_view(), name="lesson-attendance"),
    path(O + "applications/<int:pk>/to-lead/", v.ApplicationToLeadView.as_view(), name="application-to-lead"),
]
