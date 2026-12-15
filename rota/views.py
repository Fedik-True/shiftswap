from datetime import date, timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Prefetch, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import services
from .forms import OfferForm, RejectForm, RotaForm, TakeForm
from .ical import build_calendar
from .models import Membership, Shift, SwapRequest

CALENDAR_DAYS = 14


def team_required(view):
    @login_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        membership = getattr(request.user, "membership", None)
        if membership is None:
            return render(request, "rota/no_team.html", status=403)
        request.membership = membership
        request.team = membership.team
        return view(request, *args, **kwargs)

    return wrapper


def lead_required(view):
    @team_required
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.membership.is_lead:
            raise PermissionDenied("Only team leads can open this page.")
        return view(request, *args, **kwargs)

    return wrapper


def _active_requests():
    return Prefetch(
        "swap_requests",
        queryset=SwapRequest.objects.filter(status__in=SwapRequest.ACTIVE),
        to_attr="active_requests",
    )


@team_required
def dashboard(request):
    user = request.user
    now = timezone.now()
    today = timezone.localdate()
    upcoming = list(
        Shift.objects.filter(worker=user, ends_at__gt=now)
        .select_related("shift_type")
        .prefetch_related(_active_requests())[:8]
    )
    month_start = today.replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    month_shifts = Shift.objects.filter(worker=user, day__gte=month_start, day__lt=next_month)
    my_requests = (
        SwapRequest.objects.filter(Q(requested_by=user) | Q(taken_by=user))
        .select_related("shift__shift_type", "requested_by", "taken_by", "return_shift__shift_type")
        .order_by("-created_at")[:6]
    )
    context = {
        "upcoming": upcoming,
        "offer_form": OfferForm(),
        "month_hours": sum(s.hours for s in month_shifts),
        "month_count": month_shifts.count(),
        "month_label": f"{today:%B}",
        "board_count": SwapRequest.objects.filter(
            shift__team=request.team, status=SwapRequest.Status.OPEN, shift__starts_at__gt=now
        )
        .exclude(requested_by=user)
        .count(),
        "pending_count": SwapRequest.objects.filter(shift__team=request.team, status=SwapRequest.Status.PENDING).count()
        if request.membership.is_lead
        else 0,
        "my_requests": my_requests,
        "calendar_url": request.build_absolute_uri(reverse("rota:ical", args=[request.membership.calendar_token])),
    }
    return render(request, "rota/dashboard.html", context)


def _parse_start(value: str | None) -> date:
    today = timezone.localdate()
    if value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return today - timedelta(days=today.weekday())


@team_required
def team_calendar(request):
    team = request.team
    start = _parse_start(request.GET.get("from"))
    days = [start + timedelta(days=n) for n in range(CALENDAR_DAYS)]
    end = days[-1] + timedelta(days=1)
    today = timezone.localdate()

    shifts = Shift.objects.filter(team=team, day__gte=start, day__lt=end).select_related("shift_type")
    offered = set(
        SwapRequest.objects.filter(shift__in=shifts, status__in=SwapRequest.ACTIVE).values_list("shift_id", flat=True)
    )
    by_person: dict = {}
    for shift in shifts:
        by_person.setdefault(shift.worker_id, {})[shift.day] = shift

    shift_types = list(team.shift_types.all())
    coverage = {(t.pk, d): 0 for t in shift_types for d in days}
    rows = []
    for membership in Membership.objects.filter(team=team).select_related("user"):
        mine = by_person.get(membership.user_id, {})
        cells = []
        hours = 0.0
        for day in days:
            shift = mine.get(day)
            if shift:
                hours += shift.hours
                coverage[(shift.shift_type_id, day)] += 1
            cells.append(
                {
                    "shift": shift,
                    "offered": bool(shift and shift.pk in offered),
                    "today": day == today,
                    "weekend": day.weekday() >= 5,
                }
            )
        rows.append(
            {"membership": membership, "cells": cells, "hours": hours, "is_me": membership.user_id == request.user.pk}
        )

    coverage_rows = [
        {
            "type": t,
            "cells": [{"count": coverage[(t.pk, d)], "today": d == today, "weekend": d.weekday() >= 5} for d in days],
        }
        for t in shift_types
    ]
    context = {
        "days": [{"date": d, "today": d == today, "weekend": d.weekday() >= 5} for d in days],
        "rows": rows,
        "coverage_rows": coverage_rows,
        "shift_types": shift_types,
        "prev_start": start - timedelta(days=7),
        "next_start": start + timedelta(days=7),
        "start": start,
        "end": days[-1],
    }
    return render(request, "rota/calendar.html", context)


@team_required
def board(request):
    now = timezone.now()
    open_requests = (
        SwapRequest.objects.filter(shift__team=request.team, status=SwapRequest.Status.OPEN, shift__starts_at__gt=now)
        .select_related("shift__shift_type", "requested_by")
        .order_by("shift__starts_at")
    )
    context = {
        "others": [r for r in open_requests if r.requested_by_id != request.user.pk],
        "mine": SwapRequest.objects.filter(requested_by=request.user, status__in=SwapRequest.ACTIVE)
        .select_related("shift__shift_type", "taken_by", "return_shift__shift_type")
        .order_by("shift__starts_at"),
    }
    return render(request, "rota/board.html", context)


@require_POST
@team_required
def offer(request, pk):
    shift = get_object_or_404(Shift, pk=pk, team=request.team)
    form = OfferForm(request.POST)
    if form.is_valid():
        try:
            services.offer_shift(shift, request.user, form.cleaned_data["note"])
            messages.success(
                request, f"Your {shift.shift_type.name.lower()} shift on {shift.day:%a %d %b} is on the board."
            )
        except services.SwapError as exc:
            messages.error(request, str(exc))
    return redirect("rota:dashboard")


@team_required
def take(request, pk):
    swap = get_object_or_404(
        SwapRequest.objects.select_related("shift__shift_type", "shift__team", "requested_by"),
        pk=pk,
        shift__team=request.team,
    )
    form = TakeForm(request.POST or None, user=request.user)
    problems = None
    if request.method == "POST" and form.is_valid():
        try:
            services.take(swap, request.user, form.cleaned_data["return_shift"])
        except services.SwapBlocked as exc:
            problems = exc.problems
        except services.SwapError as exc:
            messages.error(request, str(exc))
            return redirect("rota:board")
        else:
            if swap.status == SwapRequest.Status.APPROVED:
                messages.success(request, "Done. The shift is yours now.")
            else:
                messages.success(
                    request, "Taken. Your lead still has to approve it, you will see it on your dashboard."
                )
            return redirect("rota:dashboard")

    preview = None
    can_take = swap.status == SwapRequest.Status.OPEN and swap.requested_by_id != request.user.pk
    if request.method == "GET" and can_take:
        preview = services.swap_problems(swap, request.user)
    return render(
        request,
        "rota/take.html",
        {"swap": swap, "form": form, "problems": problems, "preview": preview, "can_take": can_take},
    )


@require_POST
@team_required
def cancel(request, pk):
    swap = get_object_or_404(SwapRequest, pk=pk, shift__team=request.team)
    try:
        services.cancel(swap, request.user)
        messages.success(request, "Request cancelled. The shift stays with you.")
    except services.SwapError as exc:
        messages.error(request, str(exc))
    return redirect(request.POST.get("next") or "rota:board")


@require_POST
@team_required
def withdraw(request, pk):
    swap = get_object_or_404(SwapRequest, pk=pk, shift__team=request.team)
    try:
        services.withdraw(swap, request.user)
        messages.success(request, "You stepped back. The shift is on the board again.")
    except services.SwapError as exc:
        messages.error(request, str(exc))
    return redirect("rota:dashboard")


@lead_required
def approvals(request):
    pending = list(
        SwapRequest.objects.filter(shift__team=request.team, status=SwapRequest.Status.PENDING)
        .select_related("shift__shift_type", "shift__team", "requested_by", "taken_by", "return_shift__shift_type")
        .order_by("shift__starts_at")
    )
    for swap in pending:
        swap.problems = services.swap_problems(swap, swap.taken_by, swap.return_shift)
    recent = (
        SwapRequest.objects.filter(
            shift__team=request.team, status__in=[SwapRequest.Status.APPROVED, SwapRequest.Status.REJECTED]
        )
        .select_related("shift__shift_type", "requested_by", "taken_by", "decided_by")
        .order_by("-decided_at")[:10]
    )
    return render(request, "rota/approvals.html", {"pending": pending, "recent": recent, "reject_form": RejectForm()})


@require_POST
@lead_required
def approve(request, pk):
    swap = get_object_or_404(SwapRequest, pk=pk, shift__team=request.team)
    try:
        services.approve(swap, request.user)
        messages.success(request, "Approved. Both calendars are updated.")
    except services.SwapBlocked as exc:
        details = "; ".join(v.message for found in exc.problems.values() for v in found)
        messages.error(request, f"Cannot approve: {details}")
    except services.SwapError as exc:
        messages.error(request, str(exc))
    return redirect("rota:approvals")


@require_POST
@lead_required
def reject(request, pk):
    swap = get_object_or_404(SwapRequest, pk=pk, shift__team=request.team)
    form = RejectForm(request.POST)
    comment = form.cleaned_data["comment"] if form.is_valid() else ""
    try:
        services.reject(swap, request.user, comment)
        messages.success(request, "Rejected. The shift stays where it was.")
    except services.SwapError as exc:
        messages.error(request, str(exc))
    return redirect("rota:approvals")


@lead_required
def rota_builder(request):
    form = RotaForm(request.POST or None, team=request.team)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        result = services.generate_rota(
            request.team,
            list(data["members"]),
            data["pattern"],
            data["start"],
            data["days"],
            data["stagger"],
            data["offset"],
        )
        note = f" Skipped {result.skipped} days that already had a shift." if result.skipped else ""
        messages.success(request, f"Created {result.created} shifts.{note}")
        return redirect(f"{reverse('rota:calendar')}?from={data['start'].isoformat()}")
    return render(request, "rota/rota_builder.html", {"form": form})


def ical_feed(request, token):
    try:
        membership = Membership.objects.select_related("user", "team").get(calendar_token=token)
    except Membership.DoesNotExist as exc:
        raise Http404 from exc
    now = timezone.now()
    shifts = Shift.objects.filter(
        worker=membership.user, starts_at__gte=now - timedelta(days=30), starts_at__lte=now + timedelta(days=180)
    ).select_related("shift_type", "team")
    body = build_calendar(shifts, f"Shifts, {membership.team.name}", host=request.get_host())
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Cache-Control"] = "private, max-age=900"
    return response


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
