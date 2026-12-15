from django.contrib import admin

from .models import Membership, Shift, ShiftType, SwapRequest, Team


class ShiftTypeInline(admin.TabularInline):
    model = ShiftType
    extra = 0


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0
    autocomplete_fields = ["user"]


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ["name", "min_rest_hours", "max_consecutive_days", "max_hours_7d", "requires_approval"]
    inlines = [ShiftTypeInline, MembershipInline]


@admin.register(Shift)
class ShiftAdmin(admin.ModelAdmin):
    list_display = ["day", "shift_type", "worker", "team"]
    list_filter = ["team", "shift_type"]
    date_hierarchy = "day"
    search_fields = ["worker__username", "worker__first_name", "worker__last_name"]


@admin.register(SwapRequest)
class SwapRequestAdmin(admin.ModelAdmin):
    list_display = ["shift", "requested_by", "taken_by", "status", "created_at"]
    list_filter = ["status"]
