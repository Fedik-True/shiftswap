from datetime import timedelta

from django import forms
from django.contrib.auth import get_user_model
from django.utils import timezone

from . import patterns
from .models import Shift


class OfferForm(forms.Form):
    note = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "e.g. Dentist in the morning, happy to trade for any night"}),
    )


class TakeForm(forms.Form):
    return_shift = forms.ModelChoiceField(
        queryset=Shift.objects.none(),
        required=False,
        empty_label="Nothing, I just take it",
        label="Give back one of your shifts",
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["return_shift"].queryset = (
            Shift.objects.filter(worker=user, starts_at__gt=timezone.now())
            .select_related("shift_type")
            .order_by("starts_at")[:40]
        )
        self.fields["return_shift"].label_from_instance = lambda s: f"{s.shift_type.name}, {s.day:%a %d %b}"


class RejectForm(forms.Form):
    comment = forms.CharField(max_length=200, required=False)


class RotaForm(forms.Form):
    members = forms.ModelMultipleChoiceField(
        queryset=get_user_model().objects.none(), widget=forms.CheckboxSelectMultiple
    )
    pattern = forms.CharField(
        max_length=60,
        initial="DDNN----",
        help_text="Shift codes in order, - for a day off. DDNN---- is 2 days, 2 nights, 4 off.",
    )
    start = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    days = forms.IntegerField(min_value=1, max_value=366, initial=56)
    stagger = forms.IntegerField(
        min_value=0,
        max_value=60,
        initial=2,
        help_text="Each next person starts this many days later in the cycle.",
    )
    offset = forms.IntegerField(
        min_value=0,
        max_value=60,
        initial=0,
        help_text="Where in the cycle the first person starts. 0 is the first letter.",
    )

    def __init__(self, *args, team, **kwargs):
        super().__init__(*args, **kwargs)
        self.team = team
        self.fields["members"].queryset = (
            get_user_model().objects.filter(membership__team=team).order_by("membership__crew", "first_name")
        )
        self.fields["members"].label_from_instance = lambda u: (
            f"{u.get_full_name() or u.username}" + (f" (crew {u.membership.crew})" if u.membership.crew else "")
        )
        self.fields["start"].initial = timezone.localdate() + timedelta(days=(7 - timezone.localdate().weekday()) % 7)

    def clean_pattern(self):
        value = self.cleaned_data["pattern"]
        try:
            codes = {c for c in patterns.parse(value) if c}
        except patterns.PatternError as exc:
            raise forms.ValidationError(str(exc)) from exc
        known = set(self.team.shift_types.values_list("code", flat=True))
        missing = sorted(codes - known)
        if missing:
            raise forms.ValidationError(
                f"Unknown shift code {', '.join(missing)}. This team has: {', '.join(sorted(known)) or 'none yet'}."
            )
        return value
