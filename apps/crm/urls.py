from django.urls import path

from . import academic_views as av
from . import finance_views as fv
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
    path(O + "assessments/", av.AssessmentListCreateView.as_view(), name="assessment-list"),
    path(O + "assessments/<int:pk>/", av.AssessmentDetailView.as_view(), name="assessment-detail"),
    path(O + "assessments/<int:pk>/grades/", av.AssessmentGradesView.as_view(), name="assessment-grades"),
    path(O + "groups/<int:pk>/gradebook/", av.GroupGradebookView.as_view(), name="group-gradebook"),
    path(O + "students/<int:pk>/grades/", av.StudentGradesView.as_view(), name="student-grades"),
    path(O + "homework/", av.HomeworkListCreateView.as_view(), name="homework-list"),
    path(O + "homework/<int:pk>/", av.HomeworkDetailView.as_view(), name="homework-detail"),
    path(O + "homework/<int:pk>/results/", av.HomeworkResultsView.as_view(), name="homework-results"),
    path(O + "materials/", av.MaterialListCreateView.as_view(), name="material-list"),
    path(O + "materials/<int:pk>/", av.MaterialDetailView.as_view(), name="material-detail"),
    path(O + "materials/<int:pk>/download/", av.MaterialDownloadView.as_view(), name="material-download"),
    path(O + "finance/payments/", fv.PaymentListCreateView.as_view(), name="fin-payment-list"),
    path(O + "finance/payments/<int:pk>/", fv.PaymentDetailView.as_view(), name="fin-payment-detail"),
    path(O + "finance/payments/<int:pk>/void/", fv.PaymentVoidView.as_view(), name="fin-payment-void"),
    path(O + "finance/expenses/", fv.ExpenseListCreateView.as_view(), name="fin-expense-list"),
    path(O + "finance/expenses/<int:pk>/", fv.ExpenseDetailView.as_view(), name="fin-expense-detail"),
    path(O + "finance/expenses/<int:pk>/void/", fv.ExpenseVoidView.as_view(), name="fin-expense-void"),
    path(O + "finance/debtors/", fv.DebtorsView.as_view(), name="fin-debtors"),
    path(O + "finance/summary/", fv.FinanceSummaryView.as_view(), name="fin-summary"),
    path(O + "students/<int:pk>/balance/", fv.StudentBalanceView.as_view(), name="student-balance"),
]
