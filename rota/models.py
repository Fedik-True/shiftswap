import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from .rules import elapsed


def new_calendar_token() -> str:
    return secrets.token_urlsafe(24)


class Team(models.Model):
    name = models.CharField(max_length=100)
    min_rest_hours = models.PositiveSmallIntegerField(default=11, help_text="Minimum rest between two shifts.")
    max_consecutive_days = models.PositiveSmallIntegerField(default=6)
    max_hours_7d = models.PositiveSmallIntegerField(default=60, help_text="Limit for any rolling 7-day window.")
    requires_approval = models.BooleanField(default=True, help_text="A lead has to approve every swap.")

    def __str__(self) -> str:
        return self.name


class Membership(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="membership")
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="memberships")
    is_lead = models.BooleanField(default=False)
    crew = models.CharField(max_length=20, blank=True, help_text="Optional crew or group, e.g. A, B, C, D.")
    calendar_token = models.CharField(max_length=64, unique=True, default=new_calendar_token, editable=False)

    class Meta:
        ordering = ["crew", "user__first_name", "user__username"]

    def __str__(self) -> str:
        return f"{self.user} in {self.team}"


class ShiftType(models.Model):
    TONES = [(1, "Amber"), (2, "Indigo"), (3, "Teal"), (4, "Rose"), (5, "Slate"), (6, "Lime")]

    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="shift_types")
    name = models.CharField(max_length=40)
    code = models.CharField(max_length=1, help_text="One letter used in rotation patterns, e.g. D or N.")
    start_time = models.TimeField()
    hours = models.PositiveSmallIntegerField(default=12)
    tone = models.PositiveSmallIntegerField(choices=TONES, default=1)

    class Meta:
        ordering = ["start_time"]
        constraints = [models.UniqueConstraint(fields=["team", "code"], name="unique_shift_code_per_team")]

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"

    def bounds_for(self, day) -> tuple[datetime, datetime]:
        start = timezone.make_aware(datetime.combine(day, self.start_time))
        return start, start + timedelta(hours=self.hours)


class Shift(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="shifts")
    worker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="shifts")
    shift_type = models.ForeignKey(ShiftType, on_delete=models.PROTECT, related_name="shifts")
    day = models.DateField(help_text="The day the shift starts on.")
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    class Meta:
        ordering = ["starts_at"]
        constraints = [models.UniqueConstraint(fields=["worker", "starts_at"], name="one_shift_per_start")]
        indexes = [models.Index(fields=["team", "day"])]

    def __str__(self) -> str:
        return f"{self.shift_type.name} on {self.day:%a %d %b} ({self.worker})"

    @property
    def hours(self) -> float:
        return elapsed(self.starts_at, self.ends_at).total_seconds() / 3600

    @property
    def is_future(self) -> bool:
        return self.starts_at > timezone.now()

    def active_request(self):
        return self.swap_requests.filter(status__in=SwapRequest.ACTIVE).first()


class SwapRequest(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "On the board"
        PENDING = "pending", "Waiting for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    ACTIVE = (Status.OPEN, Status.PENDING)

    shift = models.ForeignKey(Shift, on_delete=models.CASCADE, related_name="swap_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="swap_requests")
    note = models.CharField(max_length=200, blank=True)
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="taken_swaps"
    )
    return_shift = models.ForeignKey(
        Shift,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="offered_in_swaps",
        help_text="Shift the colleague gives back. Empty means they simply take it over.",
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="decided_swaps"
    )
    lead_comment = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.shift} [{self.get_status_display()}]"

    @property
    def is_trade(self) -> bool:
        return self.return_shift_id is not None
