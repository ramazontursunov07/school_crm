"""Maktab xodimlari: kadrlar profili, dars yuklamasi, joriy ish haqi sxemasi va nofaol qilishdan oldingi tekshiruv.

Rol, filial va faollik `Membership` da (xodimlarni taklif qilish/rolini o'zgartirish `organizations/<id>/members/`);
bu modul shu ma'lumotni maktab kadrlar ma'lumoti va yuklama bilan birlashtirib ko'rsatadi.
"""

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.audit.services import log_action
from apps.crm.models import SalaryScheme
from apps.organizations.models import Membership

from .curriculum_utils import hours_map
from .models import (
    AcademicYear,
    JournalLessonStatus,
    SchoolClass,
    SchoolLesson,
    StaffProfile,
    TeachingAssignment,
    TimetableEntry,
)
from .services import _lock_org


def person_name(user):
    return user.get_full_name().strip() or user.username


def resolve_year(org, year_id=None):
    qs = AcademicYear.objects.filter(organization=org)
    if year_id is not None:
        return qs.filter(pk=year_id).first()
    return qs.filter(is_current=True).first()


def teaching_load(org, year):
    """{user_id: {classes, subjects, hours_per_week}} — yil bo'yicha biriktirishlardan."""
    if year is None:
        return {}
    hours = hours_map(org)
    rows = {}
    for a in TeachingAssignment.objects.filter(organization=org, school_class__year=year).select_related("school_class"):
        r = rows.setdefault(a.teacher_id, {"classes": set(), "subjects": set(), "hours_per_week": 0})
        r["classes"].add(a.school_class_id)
        r["subjects"].add(a.subject_id)
        r["hours_per_week"] += hours.get((a.school_class.level_id, a.subject_id), 0)
    return {k: {"classes": len(v["classes"]), "subjects": len(v["subjects"]), "hours_per_week": v["hours_per_week"]}
            for k, v in rows.items()}


def _homeroom(org, year):
    out = {}
    if year is None:
        return out
    for c in SchoolClass.objects.filter(organization=org, year=year, homeroom_teacher__isnull=False).select_related("level"):
        out.setdefault(c.homeroom_teacher_id, []).append(c.name)
    return out


def _current_schemes(org, today):
    out = {}
    for s in SalaryScheme.objects.filter(organization=org, effective_from__lte=today).order_by("-effective_from", "-id"):
        out.setdefault(s.user_id, s)
    return out


def _row(m, profile, load, homeroom, scheme, with_salary):
    u = m.user
    row = {
        "user": u.pk, "name": person_name(u), "email": u.email, "phone": u.phone or "",
        "role": m.role, "role_label": m.get_role_display(), "is_active": m.is_active,
        "branch": m.branch_id, "branch_name": m.branch.name if m.branch_id else None,
        "position": profile.position if profile else "",
        "employment_type": profile.employment_type if profile else "full_time",
        "hired_on": profile.hired_on if profile else None,
        "qualification": profile.qualification if profile else "",
        "classes": load.get("classes", 0), "subjects": load.get("subjects", 0),
        "hours_per_week": load.get("hours_per_week", 0), "homeroom_classes": homeroom,
    }
    if with_salary:
        row["salary"] = None if scheme is None else {
            "kind": scheme.kind, "amount": scheme.amount, "percent": scheme.percent,
            "effective_from": scheme.effective_from}
    return row


def staff_list(org, *, year=None, active="1", role=None, q="", with_salary=False):
    year = year or resolve_year(org)
    ms = Membership.objects.filter(organization=org).select_related("user", "branch")
    if active == "1":
        ms = ms.filter(is_active=True)
    elif active == "0":
        ms = ms.filter(is_active=False)
    if role:
        ms = ms.filter(role=role)
    profiles = {p.user_id: p for p in StaffProfile.objects.filter(organization=org)}
    if q:
        ids = [p.user_id for p in profiles.values() if q.lower() in p.position.lower()]
        ms = ms.filter(Q(user__first_name__icontains=q) | Q(user__last_name__icontains=q)
                       | Q(user__username__icontains=q) | Q(user__email__icontains=q)
                       | Q(user__phone__icontains=q) | Q(user_id__in=ids))
    load, home = teaching_load(org, year), _homeroom(org, year)
    schemes = _current_schemes(org, timezone.localdate()) if with_salary else {}
    rows = [_row(m, profiles.get(m.user_id), load.get(m.user_id, {}), home.get(m.user_id, []),
                 schemes.get(m.user_id), with_salary) for m in ms]
    rows.sort(key=lambda r: (not r["is_active"], r["name"].lower(), r["user"]))
    return rows


def staff_detail(org, user_id, *, year=None, with_salary=False):
    m = Membership.objects.filter(organization=org, user_id=user_id).select_related("user", "branch").first()
    if m is None:
        raise NotFound("Xodim topilmadi.")
    year = year or resolve_year(org)
    profile = StaffProfile.objects.filter(organization=org, user_id=user_id).first()
    scheme = _current_schemes(org, timezone.localdate()).get(user_id) if with_salary else None
    row = _row(m, profile, teaching_load(org, year).get(user_id, {}), _homeroom(org, year).get(user_id, []),
               scheme, with_salary)
    row["note"] = profile.note if profile else ""
    row["updated_at"] = profile.updated_at if profile else None
    return row


@transaction.atomic
def update_profile(*, organization, user_id, actor, data, request=None):
    _lock_org(organization)
    if not Membership.objects.filter(organization=organization, user_id=user_id).exists():
        raise NotFound("Xodim topilmadi.")
    try:
        with transaction.atomic():
            profile, _ = StaffProfile.objects.get_or_create(organization=organization, user_id=user_id)
    except IntegrityError:  # qulf ostida bo'lmasligi kerak, lekin zaxira
        profile = StaffProfile.objects.get(organization=organization, user_id=user_id)
    changed = {}
    for k, v in data.items():
        if getattr(profile, k) != v:
            changed[k] = str(v)
            setattr(profile, k, v)
    if changed:
        profile.updated_by = actor
        profile.save()
        log_action(action="staff_profile.updated", organization=organization, actor=actor, target=profile,
                   metadata={"user": user_id, "fields": sorted(changed)}, request=request)
    return profile


def dependencies(org, user_id, year):
    """Xodimni nofaol qilishdan oldin: unga bog'liq biriktirish, sinf rahbarligi, jadval va rejadagi darslar."""
    if not Membership.objects.filter(organization=org, user_id=user_id).exists():
        raise NotFound("Xodim topilmadi.")
    hours = hours_map(org)
    assignments = [
        {"id": a.pk, "class_name": a.school_class.name, "subject_name": a.subject.name,
         "hours_per_week": hours.get((a.school_class.level_id, a.subject_id), 0)}
        for a in TeachingAssignment.objects.filter(organization=org, teacher_id=user_id, school_class__year=year)
        .select_related("school_class__level", "subject")] if year else []
    homeroom = _homeroom(org, year).get(user_id, [])
    timetable = TimetableEntry.objects.filter(
        organization=org, year=year, assignment__teacher_id=user_id).count() if year else 0
    upcoming = SchoolLesson.objects.filter(
        organization=org, teacher_id=user_id, status=JournalLessonStatus.SCHEDULED,
        date__gte=timezone.localdate()).count()
    return {"year": year.pk if year else None, "year_name": year.name if year else None,
            "assignments": assignments, "homeroom_classes": homeroom,
            "timetable_entries": timetable, "upcoming_lessons": upcoming,
            "clear": not (assignments or homeroom or timetable or upcoming)}
