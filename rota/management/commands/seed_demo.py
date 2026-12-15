from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from rota import services
from rota.models import Membership, Shift, ShiftType, SwapRequest, Team

TEAM_NAME = "Logistics B"
PASSWORD = "demo1234"
PEOPLE = [
    # username, first, last, crew, is_lead
    ("martin", "Martin", "Novák", "A", False),
    ("jana", "Jana", "Šimková", "A", False),
    ("peter", "Peter", "Hudák", "B", False),
    ("lucia", "Lucia", "Baranová", "B", False),
    ("tomas", "Tomáš", "Varga", "C", False),
    ("katka", "Katarína", "Mráziková", "C", False),
    ("michal", "Michal", "Holub", "D", False),
    ("lead", "Eva", "Kováčová", "D", True),
]
CREW_OFFSET = {"A": 0, "B": 2, "C": 4, "D": 6}


class Command(BaseCommand):
    help = "Create a demo team with eight people, ten weeks of 12-hour shifts and a few swap requests."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete the demo team and users first.")

    @transaction.atomic
    def handle(self, *args, reset=False, **options):
        User = get_user_model()
        if reset:
            Team.objects.filter(name=TEAM_NAME).delete()
            User.objects.filter(username__in=[p[0] for p in PEOPLE]).delete()
        if Team.objects.filter(name=TEAM_NAME).exists():
            self.stdout.write("Demo data is already there. Use --reset to start over.")
            return

        team = Team.objects.create(name=TEAM_NAME)
        ShiftType.objects.create(team=team, name="Day", code="D", start_time=time(6), hours=12, tone=1)
        ShiftType.objects.create(team=team, name="Night", code="N", start_time=time(18), hours=12, tone=2)

        users = {}
        for username, first, last, crew, is_lead in PEOPLE:
            user = User.objects.create_user(username, password=PASSWORD, first_name=first, last_name=last)
            if is_lead:
                user.is_staff = user.is_superuser = True
                user.save()
            Membership.objects.create(user=user, team=team, crew=crew, is_lead=is_lead)
            users[username] = user

        today = timezone.localdate()
        start = today - timedelta(days=today.weekday() + 21)
        for crew, offset in CREW_OFFSET.items():
            members = [users[p[0]] for p in PEOPLE if p[3] == crew]
            services.generate_rota(team, members, "DDNN----", start, days=70, stagger=0, offset=offset)

        self._make_requests(team, users)
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {TEAM_NAME}: {len(users)} people, {Shift.objects.filter(team=team).count()} shifts."
            )
        )
        self.stdout.write(f"Log in as 'lead' or 'martin', password '{PASSWORD}'.")

    def _future(self, user, skip=0, code=None):
        qs = Shift.objects.filter(worker=user, starts_at__gt=timezone.now() + timedelta(days=2)).select_related(
            "shift_type"
        )
        if code:
            qs = qs.filter(shift_type__code=code)
        return list(qs[skip : skip + 6])

    def _make_requests(self, team, users):
        services.offer_shift(
            self._future(users["jana"], code="D")[1], users["jana"], "Sister's wedding. Happy to trade for any night."
        )
        services.offer_shift(self._future(users["peter"], code="N")[0], users["peter"], "")
        services.offer_shift(
            self._future(users["katka"], skip=2)[0], users["katka"], "Exam at school that week, I'd owe you one"
        )

        # A trade waiting for the lead.
        self._first_working_trade(users["lucia"], users["tomas"], note="Can we swap? Kids are home that week.")
        # One handover that was already approved, and one that was rejected.
        approved = self._first_working_trade(users["martin"], users["michal"], note="Football tournament", trade=False)
        if approved:
            services.approve(approved, users["lead"])
        rejected = self._first_working_trade(users["katka"], users["peter"], note="", skip=3)
        if rejected:
            services.reject(rejected, users["lead"], "We are short on nights that week, sorry.")

    def _first_working_trade(self, owner, taker, note, trade=True, skip=0):
        for shift in self._future(owner, skip=skip):
            if shift.active_request():
                continue
            returns = [s for s in self._future(taker) if not s.active_request()] if trade else [None]
            for back in returns:
                request = SwapRequest(shift=shift, requested_by=owner, note=note)
                if services.swap_problems(request, taker, back):
                    continue
                request.save()
                return services.take(request, taker, back)
        return None
