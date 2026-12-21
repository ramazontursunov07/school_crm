from datetime import timedelta

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.organizations import roles

from . import schedule
from .models import Attendance, AttendanceChange, Group, Lesson, LessonStatus, Room, ScheduleSlot, Student
from .schedule_serializers import (
    AttendanceChangeSerializer,
    AttendanceInputSerializer,
    CancelSerializer,
    GenerateSerializer,
    GroupSummaryResponseSerializer,
    LessonCreateSerializer,
    LessonSerializer,
    RoomSerializer,
    RosterItemSerializer,
    SlotSerializer,
    StudentSummaryResponseSerializer,
)
from .views import CrmMixin

MAX_RANGE_DAYS = 62


def _parse_date(params, name):
    from django.utils.dateparse import parse_date

    raw = params.get(name)
    if not raw:
        return None
    try:
        value = parse_date(raw)
    except ValueError:  # 2026-13-45: ko'rinishi to'g'ri, lekin bunday sana yo'q
        value = None
    if value is None:
        raise ValidationError({name: ["Sana YYYY-MM-DD ko'rinishida bo'lishi kerak."]})
    return value


def _range(params, default_days=14, past=False):
    """past=True: default oraliq bugundan orqaga (hisobotlar uchun), aks holda oldinga (jadval)."""
    today = timezone.localdate()
    start_p, end_p = _parse_date(params, "from"), _parse_date(params, "to")
    if past:
        end = end_p or today
        start = start_p or end - timedelta(days=default_days - 1)
    else:
        start = start_p or today
        end = end_p or start + timedelta(days=default_days - 1)
    if end < start:
        raise ValidationError({"to": ["Oxirgi sana boshidan oldin bo'lmaydi."]})
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValidationError({"to": [f"Oraliq {MAX_RANGE_DAYS} kundan oshmasligi kerak."]})
    return start, end


class _ScopeMixin(CrmMixin):
    """O'qituvchi faqat o'z guruhlari va darslarini ko'radi."""

    @property
    def is_teacher(self):
        return self.membership.role == roles.Role.TEACHER

    def groups(self):
        qs = self.branch_scope(
            Group.objects.filter(organization=self.organization).select_related("teacher", "organization"))
        return qs.filter(teacher=self.request.user) if self.is_teacher else qs

    def lessons(self):
        qs = self.branch_scope(Lesson.objects.filter(group__organization=self.organization),
                               "group__branch_id").select_related(
            "group__teacher", "group__organization", "room")
        return qs.filter(group__teacher=self.request.user) if self.is_teacher else qs


# --- Xonalar -------------------------------------------------------------------


class RoomListCreateView(CrmMixin, generics.ListCreateAPIView):
    serializer_class = RoomSerializer
    permission_map = {"GET": roles.ROOM_VIEW, "POST": roles.ROOM_MANAGE}

    def get_queryset(self):
        qs = self.branch_scope(Room.objects.filter(organization=self.organization))
        p = self.request.query_params
        if p.get("active") in ("1", "true"):
            qs = qs.filter(is_active=True)
        if p.get("branch", "").isdigit():
            qs = qs.filter(branch_id=int(p["branch"]))
        return qs

    def perform_create(self, serializer):
        serializer.instance = schedule.create_room(
            organization=self.organization, user=self.request.user,
            data=self.enforce_branch(dict(serializer.validated_data)), request=self.request)


class RoomDetailView(CrmMixin, generics.RetrieveUpdateAPIView):
    serializer_class = RoomSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.ROOM_VIEW, "PATCH": roles.ROOM_MANAGE}

    def get_queryset(self):
        return self.branch_scope(Room.objects.filter(organization=self.organization))

    def perform_update(self, serializer):
        serializer.instance = schedule.update_room(
            room=serializer.instance, user=self.request.user,
            data=self.enforce_branch(dict(serializer.validated_data), current=serializer.instance),
            request=self.request)


# --- Haftalik jadval ---------------------------------------------------------------


class SlotListCreateView(_ScopeMixin, generics.ListCreateAPIView):
    serializer_class = SlotSerializer
    permission_map = {"GET": roles.SCHEDULE_VIEW, "POST": roles.SCHEDULE_MANAGE}
    pagination_class = None

    def _group(self):
        return get_object_or_404(self.groups(), pk=self.kwargs["pk"])

    def get_queryset(self):
        return ScheduleSlot.objects.filter(group=self._group()).select_related("room")

    def perform_create(self, serializer):
        serializer.instance = schedule.create_slot(
            group=self._group(), user=self.request.user,
            data=serializer.validated_data, request=self.request)


class SlotDetailView(_ScopeMixin, generics.RetrieveUpdateAPIView):
    serializer_class = SlotSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHEDULE_VIEW, "PATCH": roles.SCHEDULE_MANAGE}

    def get_queryset(self):
        group = get_object_or_404(self.groups(), pk=self.kwargs["pk"])
        return ScheduleSlot.objects.filter(group=group).select_related("room", "group")

    def get_object(self):
        return get_object_or_404(self.get_queryset(), pk=self.kwargs["slot_id"])

    def perform_update(self, serializer):
        serializer.instance = schedule.update_slot(
            slot=serializer.instance, user=self.request.user,
            data=serializer.validated_data, request=self.request)


# --- Konkret darslar ---------------------------------------------------------------


class GenerateLessonsView(_ScopeMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SCHEDULE_MANAGE}

    @extend_schema(request=GenerateSerializer, responses={200: None})
    def post(self, request, org_id, pk):
        group = get_object_or_404(self.groups(), pk=pk)
        data = GenerateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        result = schedule.generate_lessons(
            group=group, user=request.user, date_from=data.validated_data["from"],
            date_to=data.validated_data["to"], request=request)
        return Response(result)


class LessonListCreateView(_ScopeMixin, generics.ListCreateAPIView):
    permission_map = {"GET": roles.SCHEDULE_VIEW, "POST": roles.SCHEDULE_MANAGE}

    def get_serializer_class(self):
        return LessonCreateSerializer if self.request.method == "POST" else LessonSerializer

    @extend_schema(parameters=[
        OpenApiParameter("from", str), OpenApiParameter("to", str), OpenApiParameter("group", int),
        OpenApiParameter("room", int), OpenApiParameter("teacher", int), OpenApiParameter("status", str)])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        p = self.request.query_params
        start, end = _range(p)
        qs = self.lessons().filter(date__gte=start, date__lte=end)
        for key, field in (("group", "group_id"), ("room", "room_id"), ("teacher", "group__teacher_id")):
            if p.get(key, "").isdigit():
                qs = qs.filter(**{field: int(p[key])})
        if p.get("status"):
            qs = qs.filter(status=p["status"])
        return qs

    @extend_schema(request=LessonCreateSerializer, responses={201: LessonSerializer})
    def post(self, request, *args, **kwargs):
        data = LessonCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        group = get_object_or_404(self.groups(), pk=values.pop("group"))
        lesson = schedule.create_lesson(group=group, user=request.user, data=values, request=request)
        lesson = self.lessons().get(pk=lesson.pk)
        return Response(LessonSerializer(lesson).data, status=status.HTTP_201_CREATED)


class LessonDetailView(_ScopeMixin, generics.RetrieveUpdateAPIView):
    serializer_class = LessonSerializer
    http_method_names = ["get", "patch", "head", "options"]
    permission_map = {"GET": roles.SCHEDULE_VIEW, "PATCH": roles.SCHEDULE_MANAGE}

    def get_queryset(self):
        return self.lessons()

    def perform_update(self, serializer):
        schedule.update_lesson(lesson=serializer.instance, user=self.request.user,
                               data=serializer.validated_data, request=self.request)

    def update(self, request, *args, **kwargs):
        super().update(request, *args, **kwargs)
        return Response(LessonSerializer(self.lessons().get(pk=kwargs["pk"])).data)


class LessonCancelView(_ScopeMixin, APIView):
    http_method_names = ["post", "options"]
    permission_map = {"POST": roles.SCHEDULE_MANAGE}

    @extend_schema(request=CancelSerializer, responses=LessonSerializer)
    def post(self, request, org_id, pk):
        lesson = get_object_or_404(self.lessons(), pk=pk)
        data = CancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        lesson = schedule.cancel_lesson(lesson=lesson, user=request.user,
                                        reason=data.validated_data["reason"], request=request)
        return Response(LessonSerializer(self.lessons().get(pk=lesson.pk)).data)


# --- Davomat -------------------------------------------------------------------


class LessonAttendanceView(_ScopeMixin, APIView):
    permission_map = {"GET": roles.ATTENDANCE_VIEW, "PUT": roles.ATTENDANCE_MARK}
    http_method_names = ["get", "put", "head", "options"]

    def _roster(self, lesson):
        marks = {a.student_id: a for a in Attendance.objects.filter(lesson=lesson)}
        items = []
        for student in schedule.roster(lesson):
            mark = marks.get(student.pk)
            items.append({"student": student.pk, "name": str(student),
                          "status": mark.status if mark else None, "note": mark.note if mark else ""})
        return items

    @extend_schema(responses=RosterItemSerializer(many=True))
    def get(self, request, org_id, pk):
        lesson = get_object_or_404(self.lessons(), pk=pk)
        return Response(self._roster(lesson))

    @extend_schema(request=AttendanceInputSerializer, responses=RosterItemSerializer(many=True))
    def put(self, request, org_id, pk):
        lesson = get_object_or_404(self.lessons(), pk=pk)
        data = AttendanceInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        schedule.mark_attendance(
            lesson=lesson, records=data.validated_data["records"], user=request.user,
            is_teacher=self.is_teacher, request=request)
        return Response(self._roster(lesson))


class LessonAttendanceHistoryView(_ScopeMixin, APIView):
    """Davomat o'zgarishlari tarixi (kim, qachon, nimadan nimaga)."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.ATTENDANCE_VIEW}

    @extend_schema(parameters=[OpenApiParameter("student", int)], responses=AttendanceChangeSerializer(many=True))
    def get(self, request, org_id, pk):
        lesson = get_object_or_404(self.lessons(), pk=pk)
        qs = AttendanceChange.objects.filter(lesson=lesson).select_related("student", "changed_by")
        sid = request.query_params.get("student", "")
        if sid.isdigit():
            qs = qs.filter(student_id=int(sid))
        return Response(AttendanceChangeSerializer(qs, many=True).data)


class GroupAttendanceSummaryView(_ScopeMixin, APIView):
    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.ATTENDANCE_VIEW}

    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
                   responses=GroupSummaryResponseSerializer)
    def get(self, request, org_id, pk):
        group = get_object_or_404(self.groups(), pk=pk)
        start, end = _range(request.query_params, default_days=30, past=True)
        rows = Attendance.objects.filter(
            lesson__group=group, lesson__date__gte=start, lesson__date__lte=end
        ).exclude(lesson__status=LessonStatus.CANCELLED)
        held = Lesson.objects.filter(group=group, date__gte=start, date__lte=end,
                                     status=LessonStatus.HELD).count()
        students = []
        for student in Student.objects.filter(pk__in=rows.values("student")).order_by(
                "last_name", "first_name", "id"):
            students.append(dict(schedule.summarize(rows.filter(student=student)),
                                 student=student.pk, name=str(student)))
        return Response({"period": {"from": str(start), "to": str(end)}, "lessons_held": held,
                         "totals": schedule.summarize(rows), "students": students})


class StudentAttendanceSummaryView(_ScopeMixin, APIView):
    """O'quvchining davomati. O'qituvchi faqat o'z guruhlari darslari bo'yicha ko'radi."""

    http_method_names = ["get", "head", "options"]
    permission_map = {"GET": roles.ATTENDANCE_VIEW}

    @extend_schema(parameters=[OpenApiParameter("from", str), OpenApiParameter("to", str)],
                   responses=StudentSummaryResponseSerializer)
    def get(self, request, org_id, pk):
        student = get_object_or_404(self.students(), pk=pk)
        start, end = _range(request.query_params, default_days=30, past=True)
        rows = self.branch_scope(Attendance.objects.filter(
            student=student, lesson__group__organization=self.organization,
            lesson__date__gte=start, lesson__date__lte=end,
        ), "lesson__group__branch_id").exclude(lesson__status=LessonStatus.CANCELLED)
        if self.is_teacher:
            rows = rows.filter(lesson__group__teacher=request.user)
            if not rows.exists() and not student.enrollments.filter(group__teacher=request.user).exists():
                from rest_framework.exceptions import NotFound

                raise NotFound("O'quvchi topilmadi.")
        return Response({"period": {"from": str(start), "to": str(end)},
                         "totals": schedule.summarize(rows)})
