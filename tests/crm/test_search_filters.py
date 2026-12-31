"""O'quvchi, guruh va kurs qidiruvi/filtrlari (filial chegarasini oshirmaydi)."""

from tests.crm.test_branch_isolation import BranchBase, results


class SearchFilterTests(BranchBase):
    def names(self, route, key="name", **params):
        return sorted(x[key] for x in results(self.client.get(self.url(route), params)))

    def test_students_by_group_and_course(self):
        self.assertEqual(self.names("student-list", "first_name", group=self.ga["id"]), ["A-talaba"])
        self.assertEqual(self.names("student-list", "first_name", course=self.course_["id"]),
                         ["A-talaba", "B-talaba"])
        self.assertEqual(self.names("student-list", "first_name", group=self.gb["id"], q="a-"), [])

    def test_left_students_not_listed_in_group_filter(self):
        enr = self.client.get(self.url("group-enrollments", self.ga["id"])).json()
        eid = (enr["results"] if isinstance(enr, dict) else enr)[0]["id"]
        r = self.client.post(self.url("enrollment-leave", self.ga["id"], eid), {"reason": "x"})
        self.assertIn(r.status_code, (200, 201, 204), r.content)
        self.assertEqual(self.names("student-list", "first_name", group=self.ga["id"]), [])

    def test_courses_filter_by_branch_and_q(self):
        ca = self.course("Alfa", branch=self.a.pk)
        self.course("Beta", branch=self.b.pk)
        self.assertEqual(self.names("course-list", branch=self.a.pk), ["Alfa"])
        self.assertEqual(self.names("course-list", q="bet"), ["Beta"])
        self.assertIn(ca["id"], [c["id"] for c in results(self.client.get(self.url("course-list")))])

    def test_restricted_user_cannot_widen_with_filters(self):
        self.as_(self.adm)
        self.assertEqual(self.names("student-list", "first_name", branch=self.b.pk), [])
        self.assertEqual(self.names("student-list", "first_name", group=self.gb["id"]), [])
        self.assertEqual(self.names("group-list", branch=self.b.pk), [])
        self.assertEqual(self.names("student-list", "first_name", q="B-talaba"), [])
