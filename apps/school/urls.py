from django.urls import path

from . import views as v

O = "organizations/<int:org_id>/school/"

urlpatterns = [
    path(O + "years/", v.YearListCreateView.as_view(), name="school-year-list"),
    path(O + "years/<int:pk>/", v.YearDetailView.as_view(), name="school-year-detail"),
    path(O + "years/<int:pk>/make-current/", v.YearMakeCurrentView.as_view(), name="school-year-current"),
    path(O + "years/<int:pk>/terms/", v.TermListCreateView.as_view(), name="school-term-list"),
    path(O + "terms/<int:pk>/", v.TermDetailView.as_view(), name="school-term-detail"),
    path(O + "classes/", v.ClassListCreateView.as_view(), name="school-class-list"),
    path(O + "classes/<int:pk>/", v.ClassDetailView.as_view(), name="school-class-detail"),
]
