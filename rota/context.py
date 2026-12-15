from django.conf import settings

from .models import SwapRequest


def navigation(request):
    """Counts for the badges in the top bar."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"demo_mode": settings.DEMO_MODE}
    membership = getattr(user, "membership", None)
    if membership is None:
        return {"demo_mode": settings.DEMO_MODE}
    pending = 0
    if membership.is_lead:
        pending = SwapRequest.objects.filter(
            shift__team_id=membership.team_id, status=SwapRequest.Status.PENDING
        ).count()
    return {"nav_membership": membership, "nav_pending": pending, "demo_mode": settings.DEMO_MODE}
