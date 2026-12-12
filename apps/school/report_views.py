from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.crm.schedule_views import _parse_date
from apps.organizations import roles
from apps.organizations.models import Branch

from . import reports
from .models import AcademicYear
from .report_serializers import (
    ClassesReportSerializer,
    FinanceReportSerializer,
    SchoolOverviewSerializer,
    TeachersReportSerializer,
)
from .views import SchoolMixin

MAX_DAYS = 366
_PERIOD = [OpenApiParameter("from", str), OpenApiParameter("to", str)]
_PARAMS = _PERIOD + [OpenApiParameter("branch", int)]


class _ReportMixin(SchoolMixin):
    http_method_names = ["get", "head", "options"]

    def period(self):
        today = timezone.localdate()
        p = self.request.query_params
        start = _parse_date(p, "from") or today.replace(day=1)
        end = _parse_date(p, "to") or today
        if end < start:
            raise ValidationError({"to": ["Oxirgi sana boshidan oldin bo'lmaydi."]})
        if (end - start).days + 1 > MAX_DAYS:
            raise ValidationError({"to": [f"Oraliq {MAX_DAYS} kundan oshmasligi kerak."]})
        return start, end

    def forced_branch(self):
        """Filialga biriktirilgan (egasi/direktor bo'lmagan) xodim faqat o'z filialini ko'radi."""
        m = self.membership
        if m.branch_id and m.role not in (roles.Role.OWNER, roles.Role.DIRECTOR):
            return m.branch_id
        return None

    def branch_filter(self):
        raw = self.request.query_params.get("branch", "")
        requested = None
        if raw:
            if not raw.isdigit() or not Branch.objects.filter(pk=int(raw), organization=self.organization).exists():
                raise ValidationError({"branch": ["Filial topilmadi."]})
            requested = int(raw)
        forced = self.forced_branch()
        if forced and requested and requested != forced:
            raise PermissionDenied("Siz faqat o'z filialingiz hisobotini ko'ra olasiz.", code="branch_forbidden")
        return forced or requested

    def can_see_finance(self):
        return roles.has_permission(self.membership.role, roles.FINANCE_REPORT)


def _period(start, end):
    return {"from": start, "to": end}


class OverviewView(_ReportMixin, APIView):
    permission_map = {"GET": roles.REPORT_VIEW}

    @extend_schema(parameters=_PARAMS, responses=SchoolOverviewSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        branch = self.branch_filter()
        data = reports.overview(self.organization, start, end, branch, with_finance=self.can_see_finance())
        data.update(period=_period(start, end), branch=branch)
        return Response(SchoolOverviewSerializer(data).data)


class ClassesReportView(_ReportMixin, APIView):
    permission_map = {"GET": roles.REPORT_VIEW}

    @extend_schema(parameters=_PARAMS + [OpenApiParameter("year", int)], responses=ClassesReportSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        raw = request.query_params.get("year", "")
        year = None
        if raw:
            year = get_object_or_404(AcademicYear.objects.filter(organization=self.organization),
                                     pk=int(raw) if raw.isdigit() else 0)
        rows = reports.classes_report(self.organization, start, end, self.branch_filter(), year)
        return Response(ClassesReportSerializer({"period": _period(start, end), "classes": rows}).data)


class TeachersReportView(_ReportMixin, APIView):
    permission_map = {"GET": roles.REPORT_VIEW}

    @extend_schema(parameters=_PARAMS, responses=TeachersReportSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        rows = reports.teachers_report(self.organization, start, end, self.branch_filter())
        return Response(TeachersReportSerializer({"period": _period(start, end), "teachers": rows}).data)


class FinanceReportView(_ReportMixin, APIView):
    permission_map = {"GET": roles.FINANCE_REPORT}

    @extend_schema(parameters=_PARAMS, responses=FinanceReportSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        branch = self.branch_filter()
        data = reports.finance_report(self.organization, start, end, branch)
        data.update(period=_period(start, end), branch=branch)
        return Response(FinanceReportSerializer(data).data)
    