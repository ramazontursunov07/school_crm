from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import staff as svc
from .models import AcademicYear
from .staff_serializers import (
    StaffDependenciesSerializer,
    StaffDetailSerializer,
    StaffProfileUpdateSerializer,
    StaffRowSerializer,
)
from .views import SchoolMixin


def _year(view):
    raw = view.request.query_params.get("year", "")
    if not raw:
        return svc.resolve_year(view.organization)
    if not raw.isdigit():
        raise ValidationError({"year": ["O'quv yili raqam bo'lishi kerak."]})
    return get_object_or_404(AcademicYear.objects.filter(organization=view.organization), pk=int(raw))


class StaffListView(SchoolMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(parameters=[
        OpenApiParameter("year", int), OpenApiParameter("q", str),
        OpenApiParameter("role", str, enum=roles.Role.values),
        OpenApiParameter("active", str, enum=["1", "0", "all"], description="Standart: faqat faollar")],
        responses=StaffRowSerializer(many=True))
    def get(self, request, org_id):
        p = request.query_params
        role = p.get("role") if p.get("role") in roles.Role.values else None
        active = p.get("active") if p.get("active") in ("1", "0", "all") else "1"
        rows = svc.staff_list(self.organization, year=_year(self), active=active, role=role,
                              q=(p.get("q") or "").strip()[:100],
                              with_salary=roles.has_permission(self.membership.role, roles.SALARY_VIEW),
                              branch_id=self.forced_branch_id)
        return Response(StaffRowSerializer(rows, many=True).data)


class StaffDetailView(SchoolMixin, APIView):
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE}

    def _detail(self, user_id):
        return StaffDetailSerializer(svc.staff_detail(
            self.organization, user_id, year=_year(self), branch_id=self.forced_branch_id,
            with_salary=roles.has_permission(self.membership.role, roles.SALARY_VIEW))).data

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses=StaffDetailSerializer)
    def get(self, request, org_id, user_id):
        return Response(self._detail(user_id))

    @extend_schema(request=StaffProfileUpdateSerializer, responses=StaffDetailSerializer)
    def patch(self, request, org_id, user_id):
        ser = StaffProfileUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        svc.update_profile(organization=self.organization, user_id=user_id, actor=request.user,
                           data=dict(ser.validated_data), request=request, branch_id=self.forced_branch_id)
        return Response(self._detail(user_id))


class StaffDependenciesView(SchoolMixin, APIView):
    """Xodimni nofaol qilishdan oldin: unga bog'liq darslar, sinflar va jadval."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_MANAGE}

    @extend_schema(parameters=[OpenApiParameter("year", int)], responses=StaffDependenciesSerializer)
    def get(self, request, org_id, user_id):
        return Response(StaffDependenciesSerializer(
            svc.dependencies(self.organization, user_id, _year(self), branch_id=self.forced_branch_id)).data)
