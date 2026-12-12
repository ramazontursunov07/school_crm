from tests.crm.test_schedule import Base as CrmBase
from tests.school.test_structure import Base as SchoolBase


class InvalidDateParamTests(CrmBase):
    """Ko'rinishi to'g'ri, lekin mavjud bo'lmagan sana (2026-13-45) 500 emas, 400 qaytarishi kerak."""

    BAD = ("2026-13-45", "2026-02-30", "2026-00-10", "abc", "2026/01/01")

    def check(self, name, *args, **params):
        response = self.client.get(self.url(name, *args), params)
        self.assertEqual(response.status_code, 400, (name, params, response.content[:200]))
        self.assertEqual(self.error_code(response), "validation_error")

    def test_bad_dates_are_400_in_crm_endpoints(self):
        student = self.student_in(self.group, "X")
        for bad in self.BAD:
            for key in ("from", "to"):
                self.check("lesson-list", **{key: bad})
            self.check("group-attendance-summary", self.group.pk, **{"from": bad})
            self.check("student-attendance-summary", student.pk, **{"from": bad})
            self.check("group-gradebook", self.group.pk, **{"from": bad})

    def test_valid_date_still_works(self):
        response = self.client.get(self.url("lesson-list"), {"from": "2026-02-28", "to": "2026-03-02"})

        self.assertEqual(response.status_code, 200)


class InvalidDateParamSchoolTests(SchoolBase):
    def test_bad_dates_are_400_in_school_endpoints(self):
        for name in ("school-report-overview", "school-report-classes", "school-report-teachers",
                     "school-report-finance"):
            for bad in ("2026-13-45", "2026-02-30"):
                response = self.client.get(self.url(name), {"from": bad})
                self.assertEqual(response.status_code, 400, (name, bad, response.content[:200]))
