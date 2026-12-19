from datetime import date, timedelta

from django.contrib.auth import get_user_model
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import timetable as svc
from .models import BellPeriod, Classroom, Holiday, SchoolClass, TimetableEntry
from .timetable_serializers import (
    BellGenerateSerializer,
    BellPeriodSerializer,
    ClassroomSerializer,
    CoverageSerializer,
    HolidaySerializer,
    ScheduleDaySerializer,
    TimetableEntrySerializer,
    TimetableMoveSerializer,
    WeekResponseSerializer,
)
from .views import SchoolMixin

User = get_user_model()
LIST_CREATE = {"GET": roles.SCHOOL_VIEW, "POST": roles.SCHOOL_MANAGE}
DETAIL = {"GET": roles.SCHOOL_VIEW, "PATCH": roles.SCHOOL_MANAGE, "DELETE": roles.SCHOOL_MANAGE}


def _int(params, name):
    v = params.get(name, "")
    return int(v) if v.isdigit() else None


def _entries(view):
    """Jadval yozuvlari; filialga biriktirilgan xodim uchun faqat o'z filiali sinflariniki."""
    return view.branch_scope(svc.entries_qs(view.organization), "school_class__branch_id")


def _parse_date(value, field):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError({field: ["Sanani YYYY-MM-DD ko'rinishida kiriting."]})


class ClassroomListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = ClassroomSerializer
    permission_map = LIST_CREATE
    pagination_class = None

    def get_queryset(self):
        qs = self.branch_scope(Classroom.objects.filter(organization=self.organization))
        p = self.request.query_params
        if p.get("active") in ("1", "true"):
            qs = qs.filter(is_active=True)
        if _int(p, "branch"):
            qs = qs.filter(branch_id=_int(p, "branch"))
        return qs

    @extend_schema(parameters=[OpenApiParameter("active", bool), OpenApiParameter("branch", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.instance = svc.create_classroom(organization=self.organization, user=self.request.user,
                                                   data=self.enforce_branch(dict(serializer.validated_data)),
                                                   request=self.request)


class ClassroomDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ClassroomSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = DETAIL

    def get_queryset(self):
        return self.branch_scope(Classroom.objects.filter(organization=self.organization))

    def perform_update(self, serializer):
        svc.update_classroom(classroom=serializer.instance, user=self.request.user,
                             data=self.enforce_branch(dict(serializer.validated_data), current=serializer.instance),
                             request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(ClassroomSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        svc.delete_classroom(classroom=instance, user=self.request.user, request=self.request)


class BellListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = BellPeriodSerializer
    permission_map = LIST_CREATE
    pagination_class = None

    def get_queryset(self):
        return BellPeriod.objects.filter(organization=self.organization)

    def perform_create(self, serializer):
        serializer.instance = svc.create_period(organization=self.organization, user=self.request.user,
                                                data=dict(serializer.validated_data), request=self.request)


class BellGenerateView(SchoolMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SCHOOL_MANAGE}

    @extend_schema(request=BellGenerateSerializer, responses={201: BellPeriodSerializer(many=True)})
    def post(self, request, org_id):
        ser = BellGenerateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        periods = svc.generate_periods(organization=self.organization, user=request.user, request=request,
                                       **ser.validated_data)
        return Response(BellPeriodSerializer(periods, many=True).data, status=status.HTTP_201_CREATED)


class BellDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = BellPeriodSerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = DETAIL

    def get_queryset(self):
        return BellPeriod.objects.filter(organization=self.organization)

    def perform_update(self, serializer):
        svc.update_period(period=serializer.instance, user=self.request.user,
                          data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(BellPeriodSerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        svc.delete_period(period=instance, user=self.request.user, request=self.request)


class TimetableListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = TimetableEntrySerializer
    permission_map = LIST_CREATE
    pagination_class = None

    def get_queryset(self):
        p = self.request.query_params
        year = svc.resolve_year(self.organization, _int(p, "year"))
        qs = _entries(self)
        if year is None:
            return qs.none()
        qs = qs.filter(year=year)
        for param, field in (("school_class", "school_class_id"), ("teacher", "assignment__teacher_id"),
                             ("classroom", "classroom_id"), ("weekday", "weekday"), ("subject", "assignment__subject_id")):
            if _int(p, param) is not None:
                qs = qs.filter(**{field: _int(p, param)})
        return qs

    @extend_schema(parameters=[OpenApiParameter("year", int, description="Berilmasa — joriy o'quv yili"),
                               OpenApiParameter("school_class", int), OpenApiParameter("teacher", int),
                               OpenApiParameter("classroom", int), OpenApiParameter("weekday", int),
                               OpenApiParameter("subject", int)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        d = serializer.validated_data
        self.check_branch_object(d["assignment"].school_class.branch_id)
        if d.get("classroom") is not None:
            self.check_branch_object(d["classroom"].branch_id, allow_null=True)
        obj = svc.add_entry(organization=self.organization, user=self.request.user, assignment=d["assignment"],
                            weekday=d["weekday"], period=d["period"], classroom=d.get("classroom"),
                            request=self.request)
        serializer.instance = _entries(self).get(pk=obj.pk)


class TimetableDetailView(SchoolMixin, APIView):
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = DETAIL

    def _obj(self, pk):
        return get_object_or_404(_entries(self), pk=pk)

    @extend_schema(responses=TimetableEntrySerializer)
    def get(self, request, org_id, pk):
        return Response(TimetableEntrySerializer(self._obj(pk)).data)

    @extend_schema(request=TimetableMoveSerializer, responses=TimetableEntrySerializer)
    def patch(self, request, org_id, pk):
        entry = self._obj(pk)
        ser = TimetableMoveSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        if ser.validated_data.get("classroom") is not None:
            self.check_branch_object(ser.validated_data["classroom"].branch_id, allow_null=True)
        svc.move_entry(entry=entry, user=request.user, data=dict(ser.validated_data), request=request)
        return Response(TimetableEntrySerializer(self._obj(pk)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, org_id, pk):
        svc.remove_entry(entry=self._obj(pk), user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TimetableWeekView(SchoolMixin, APIView):
    """Bitta sinf, o'qituvchi yoki xona uchun haftalik jadval (kunlar bo'yicha)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(parameters=[OpenApiParameter("school_class", int), OpenApiParameter("teacher", int),
                               OpenApiParameter("classroom", int), OpenApiParameter("year", int)],
                   responses=WeekResponseSerializer)
    def get(self, request, org_id):
        p = request.query_params
        keys = [k for k in ("school_class", "teacher", "classroom") if _int(p, k) is not None]
        if len(keys) != 1:
            raise ValidationError({"detail": ["school_class, teacher yoki classroom dan aynan bittasini bering."]})
        year = svc.resolve_year(self.organization, _int(p, "year"))
        qs = _entries(self).filter(year=year) if year else TimetableEntry.objects.none()
        field = {"school_class": "school_class_id", "teacher": "assignment__teacher_id",
                 "classroom": "classroom_id"}[keys[0]]
        qs = qs.filter(**{field: _int(p, keys[0])})
        days = svc.get_settings(self.organization).school_week_days
        by_day = {d: [] for d in range(days)}
        for e in qs:
            by_day.setdefault(e.weekday, []).append(e)
        data = {"year": year.pk if year else None,
                "days": [{"weekday": d, "name": svc.WEEKDAY_NAMES[d], "entries": by_day[d]} for d in sorted(by_day)]}
        return Response(WeekResponseSerializer(data).data)


class ScheduleView(SchoolMixin, APIView):
    """Sana oralig'idagi dars rejasi (bayram va o'quv yili chegaralari hisobga olingan)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str),
                               OpenApiParameter("school_class", int), OpenApiParameter("teacher", int),
                               OpenApiParameter("classroom", int)],
                   responses=ScheduleDaySerializer(many=True))
    def get(self, request, org_id):
        p = request.query_params
        start = _parse_date(p["from"], "from") if p.get("from") else date.today()
        end = _parse_date(p["to"], "to") if p.get("to") else start + timedelta(days=6)
        org = self.organization
        klass = get_object_or_404(self.branch_scope(SchoolClass.objects.filter(organization=org)),
                                  pk=_int(p, "school_class")) if _int(p, "school_class") else None
        teacher = None
        if _int(p, "teacher"):
            teacher = get_object_or_404(User.objects.filter(
                memberships__organization=org, memberships__is_active=True), pk=_int(p, "teacher"))
        room = get_object_or_404(self.branch_scope(Classroom.objects.filter(organization=org)),
                                 pk=_int(p, "classroom")) if _int(p, "classroom") else None
        days = svc.schedule_range(organization=org, start=start, end=end, school_class=klass, teacher=teacher,
                                  classroom=room, branch_id=self.forced_branch_id)
        return Response(ScheduleDaySerializer(days, many=True).data)


class CoverageView(SchoolMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.SCHOOL_VIEW}

    @extend_schema(parameters=[OpenApiParameter("year", int), OpenApiParameter("school_class", int)],
                   responses=CoverageSerializer(many=True))
    def get(self, request, org_id):
        p = request.query_params
        year = svc.resolve_year(self.organization, _int(p, "year"))
        if year is None:
            return Response([])
        klass = get_object_or_404(self.branch_scope(SchoolClass.objects.filter(organization=self.organization)),
                                  pk=_int(p, "school_class")) if _int(p, "school_class") else None
        return Response(CoverageSerializer(svc.coverage(organization=self.organization, year=year,
                                                        school_class=klass, branch_id=self.forced_branch_id),
                                           many=True).data)


class HolidayListCreateView(SchoolMixin, generics.ListCreateAPIView):
    serializer_class = HolidaySerializer
    permission_map = LIST_CREATE
    pagination_class = None

    def get_queryset(self):
        qs = Holiday.objects.filter(organization=self.organization)
        p = self.request.query_params
        if p.get("from"):
            qs = qs.filter(end_date__gte=_parse_date(p["from"], "from"))
        if p.get("to"):
            qs = qs.filter(start_date__lte=_parse_date(p["to"], "to"))
        return qs

    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.instance = svc.create_holiday(organization=self.organization, user=self.request.user,
                                                 data=dict(serializer.validated_data), request=self.request)


class HolidayDetailView(SchoolMixin, generics.RetrieveUpdateDestroyAPIView):
    serializer_class = HolidaySerializer
    http_method_names = ["get", "patch", "delete", "head", "options"]
    permission_map = DETAIL

    def get_queryset(self):
        return Holiday.objects.filter(organization=self.organization)

    def perform_update(self, serializer):
        svc.update_holiday(holiday=serializer.instance, user=self.request.user,
                           data=dict(serializer.validated_data), request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(HolidaySerializer(self.get_queryset().get(pk=kwargs["pk"])).data)

    def perform_destroy(self, instance):
        svc.delete_holiday(holiday=instance, user=self.request.user, request=self.request)
