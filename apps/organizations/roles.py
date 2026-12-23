"""Rollar va ruxsatlar.

Ruxsatlar kodda saqlanadi (bazada emas): ularni o'zgartirish kod ko'rigidan
o'tadi va testlanadi. Tashkilotga xos rollar keyingi bosqichlarda
(ota-ona, o'quvchi) shu yerga qo'shiladi.
"""

from django.db import models


class Role(models.TextChoices):
    OWNER = "owner", "Egasi"
    DIRECTOR = "director", "Direktor"
    ADMIN = "admin", "Administrator"
    ACCOUNTANT = "accountant", "Hisobchi"
    TEACHER = "teacher", "O'qituvchi"


ROLE_RANK = {
    Role.OWNER: 50,
    Role.DIRECTOR: 40,
    Role.ADMIN: 30,
    Role.ACCOUNTANT: 20,
    Role.TEACHER: 10,
}

ORG_VIEW = "org.view"
ORG_MANAGE = "org.manage"
BRANCH_VIEW = "branch.view"
BRANCH_MANAGE = "branch.manage"
BRANCH_TRANSFER = "branch.transfer"
MEMBERS_VIEW = "members.view"
MEMBERS_INVITE = "members.invite"
MEMBERS_MANAGE = "members.manage"
AUDIT_VIEW = "audit.view"
BILLING_VIEW = "billing.view"
BILLING_MANAGE = "billing.manage"
LISTING_VIEW = "listing.view"
LISTING_MANAGE = "listing.manage"
APPLICATION_VIEW = "application.view"
APPLICATION_MANAGE = "application.manage"
PROMOTION_VIEW = "promotion.view"
PROMOTION_MANAGE = "promotion.manage"
STUDENT_VIEW = "student.view"
STUDENT_MANAGE = "student.manage"
LEAD_VIEW = "lead.view"
LEAD_MANAGE = "lead.manage"
COURSE_VIEW = "course.view"
COURSE_MANAGE = "course.manage"
GROUP_VIEW = "group.view"
GROUP_MANAGE = "group.manage"
ROOM_VIEW = "room.view"
ROOM_MANAGE = "room.manage"
SCHEDULE_VIEW = "schedule.view"
SCHEDULE_MANAGE = "schedule.manage"
ATTENDANCE_VIEW = "attendance.view"
ATTENDANCE_MARK = "attendance.mark"
ACADEMIC_VIEW = "academic.view"
ACADEMIC_MANAGE = "academic.manage"
PAYMENT_VIEW = "payment.view"
PAYMENT_MANAGE = "payment.manage"
PAYMENT_VOID = "payment.void"
EXPENSE_VIEW = "expense.view"
EXPENSE_MANAGE = "expense.manage"
FINANCE_REPORT = "finance.report"
SALARY_VIEW = "salary.view"
SALARY_MANAGE = "salary.manage"
SALARY_SELF = "salary.self"
NOTIFICATION_SELF = "notification.self"
REPORT_VIEW = "report.view"
SCHOOL_VIEW = "school.view"
SCHOOL_MANAGE = "school.manage"
SCHOOL_SETTINGS = "school.settings"
SCHOOL_JOURNAL = "school.journal"
ADMISSION_VIEW = "admission.view"
ADMISSION_MANAGE = "admission.manage"

_ALL = frozenset(
    {
        ORG_VIEW,
        ORG_MANAGE,
        BRANCH_VIEW,
        BRANCH_MANAGE,
        BRANCH_TRANSFER,
        MEMBERS_VIEW,
        MEMBERS_INVITE,
        MEMBERS_MANAGE,
        AUDIT_VIEW,
        BILLING_VIEW,
        BILLING_MANAGE,
        LISTING_VIEW,
        LISTING_MANAGE,
        APPLICATION_VIEW,
        APPLICATION_MANAGE,
        PROMOTION_VIEW,
        PROMOTION_MANAGE,
        STUDENT_VIEW,
        STUDENT_MANAGE,
        LEAD_VIEW,
        LEAD_MANAGE,
        COURSE_VIEW,
        COURSE_MANAGE,
        GROUP_VIEW,
        GROUP_MANAGE,
        ROOM_VIEW,
        ROOM_MANAGE,
        SCHEDULE_VIEW,
        SCHEDULE_MANAGE,
        ATTENDANCE_VIEW,
        ATTENDANCE_MARK,
        ACADEMIC_VIEW,
        ACADEMIC_MANAGE,
        PAYMENT_VIEW,
        PAYMENT_MANAGE,
        PAYMENT_VOID,
        EXPENSE_VIEW,
        EXPENSE_MANAGE,
        FINANCE_REPORT,
        SALARY_VIEW,
        SALARY_MANAGE,
        SALARY_SELF,
        NOTIFICATION_SELF,
        REPORT_VIEW,
        SCHOOL_VIEW,
        SCHOOL_MANAGE,
        SCHOOL_SETTINGS,
        SCHOOL_JOURNAL,
        ADMISSION_VIEW,
        ADMISSION_MANAGE,
    }
)
_READ_ONLY = frozenset({ORG_VIEW, BRANCH_VIEW, MEMBERS_VIEW, LISTING_VIEW, SALARY_SELF, NOTIFICATION_SELF})

ROLE_PERMISSIONS = {
    Role.OWNER: _ALL,
    # Obuna va to'lov: boshqarish faqat egasida, ko'rish direktor va hisobchida ham.
    # Direktor tashkilot sozlamalarini (nom, davlat) boshqaradi; tashkilot TURINI faqat egasi o'zgartiradi
    # (OrganizationDetailView), chunki tur modullarga kirishni almashtiradi.
    Role.DIRECTOR: _ALL - {BILLING_MANAGE},
    Role.ADMIN: _READ_ONLY
    | {
        BRANCH_MANAGE,
        MEMBERS_INVITE,
        MEMBERS_MANAGE,
        LISTING_MANAGE,
        APPLICATION_VIEW,
        APPLICATION_MANAGE,
        PROMOTION_VIEW,
        STUDENT_VIEW,
        STUDENT_MANAGE,
        LEAD_VIEW,
        LEAD_MANAGE,
        COURSE_VIEW,
        COURSE_MANAGE,
        GROUP_VIEW,
        GROUP_MANAGE,
        ROOM_VIEW,
        ROOM_MANAGE,
        SCHEDULE_VIEW,
        SCHEDULE_MANAGE,
        ATTENDANCE_VIEW,
        ATTENDANCE_MARK,
        ACADEMIC_VIEW,
        ACADEMIC_MANAGE,
        PAYMENT_VIEW,
        PAYMENT_MANAGE,
        REPORT_VIEW,
        SCHOOL_VIEW,
        SCHOOL_MANAGE,
        SCHOOL_JOURNAL,
        ADMISSION_VIEW,
        ADMISSION_MANAGE,
    },
    Role.ACCOUNTANT: _READ_ONLY
    | {BILLING_VIEW, PROMOTION_VIEW, STUDENT_VIEW, COURSE_VIEW, GROUP_VIEW,
       ROOM_VIEW, SCHEDULE_VIEW, ATTENDANCE_VIEW,
       PAYMENT_VIEW, PAYMENT_MANAGE, PAYMENT_VOID, EXPENSE_VIEW, EXPENSE_MANAGE, FINANCE_REPORT,
       SALARY_VIEW, SALARY_MANAGE, REPORT_VIEW, SCHOOL_VIEW, ADMISSION_VIEW},
    # O'qituvchi faqat o'z guruhlarini ko'radi (view'larda cheklanadi).
    Role.TEACHER: _READ_ONLY
    | {COURSE_VIEW, GROUP_VIEW, ROOM_VIEW, SCHEDULE_VIEW, ATTENDANCE_VIEW, ATTENDANCE_MARK, SCHOOL_VIEW,
       SCHOOL_JOURNAL, ACADEMIC_VIEW, ACADEMIC_MANAGE},
}


def has_permission(role, permission):
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


# Direktor (yoki egasi) administratordan olib qo'yishi mumkin bo'lgan ruxsatlar: administratorning
# o'qish-minimumidan (`_READ_ONLY`) tashqari hamma ruxsati.
ADMIN_DELEGABLE = frozenset(ROLE_PERMISSIONS[Role.ADMIN] - _READ_ONLY)


def has_org_permission(membership, permission):
    """Rol ruxsati + tashkilot sozlamasi: direktor administratordan olib qo'ygan ruxsatlar rad etiladi."""
    if not has_permission(membership.role, permission):
        return False
    if membership.role == Role.ADMIN and permission in ADMIN_DELEGABLE:
        return permission not in (membership.organization.admin_denied_permissions or [])
    return True


def can_assign(actor_role, target_role):
    """Foydalanuvchi `target_role` rolini berishi / shu rolli odamni
    boshqarishi mumkinmi.

    Egasi hammani boshqaradi. Qolganlar faqat o'zidan pastroq rolni
    boshqaradi (o'zi bilan teng rolni ham emas).
    """
    if actor_role == Role.OWNER:
        return True
    actor_rank = ROLE_RANK.get(actor_role)
    target_rank = ROLE_RANK.get(target_role)
    if actor_rank is None or target_rank is None:
        return False
    return actor_rank > target_rank
