from django.urls import path

from . import views

app_name = "rota"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("rota/", views.team_calendar, name="calendar"),
    path("rota/build/", views.rota_builder, name="builder"),
    path("board/", views.board, name="board"),
    path("shifts/<int:pk>/offer/", views.offer, name="offer"),
    path("requests/<int:pk>/", views.take, name="take"),
    path("requests/<int:pk>/cancel/", views.cancel, name="cancel"),
    path("requests/<int:pk>/withdraw/", views.withdraw, name="withdraw"),
    path("requests/<int:pk>/approve/", views.approve, name="approve"),
    path("requests/<int:pk>/reject/", views.reject, name="reject"),
    path("approvals/", views.approvals, name="approvals"),
    path("cal/<str:token>.ics", views.ical_feed, name="ical"),
]
