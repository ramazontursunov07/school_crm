from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles
from apps.organizations.models import Branch

from . import reports
from .report_serializers import (
    BranchesReportSerializer,
    GroupsReportSerializer,
    LeadFunnelSerializer,
    OverviewSerializer,
)
from .schedule_views import _parse_date
from .views import CrmMixin

MAX_DAYS = 366
_PARAMS = [OpenApiParameter("from", str), OpenApiParameter("to", str), OpenApiParameter("branch", int)]


class _ReportMixin(CrmMixin):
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


class OverviewView(_ReportMixin, APIView):
    permission_map = {"GET": roles.REPORT_VIEW}

    @extend_schema(parameters=_PARAMS, responses=OverviewSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        branch = self.branch_filter()
        data = reports.overview(self.organization, start, end, branch, with_finance=self.can_see_finance())
        data.update(period={"from": str(start), "to": str(end)}, branch=branch)
        return Response(OverviewSerializer(data).data)


class BranchesReportView(_ReportMixin, APIView):
    permission_map = {"GET": roles.FINANCE_REPORT}

    @extend_schema(parameters=_PARAMS[:2], responses=BranchesReportSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        rows = reports.branches(self.organization, start, end, only_branch=self.forced_branch())
        return Response(BranchesReportSerializer(
            {"period": {"from": str(start), "to": str(end)}, "branches": rows}).data)


class LeadFunnelView(_ReportMixin, APIView):
    permission_map = {"GET": roles.REPORT_VIEW}

    @extend_schema(parameters=_PARAMS, responses=LeadFunnelSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        data = reports.lead_funnel(self.organization, start, end, self.branch_filter())
        data["period"] = {"from": str(start), "to": str(end)}
        return Response(LeadFunnelSerializer(data).data)


class GroupsReportView(_ReportMixin, APIView):
    permission_map = {"GET": roles.REPORT_VIEW}

    @extend_schema(parameters=_PARAMS, responses=GroupsReportSerializer)
    def get(self, request, org_id):
        start, end = self.period()
        rows = reports.groups_report(self.organization, start, end, self.branch_filter(),
                                     with_finance=self.can_see_finance())
        return Response(GroupsReportSerializer(
            {"period": {"from": str(start), "to": str(end)}, "groups": rows}).data)
