from django.conf import settings
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render

from analytics.services import consolidated_dashboard
from core.api.throttling import AuthRateThrottle
from core.tenancy import scope_to_user
from countries.models import Country
from records.models import OperationalRecord


@login_required
def dashboard(request):
    user = request.user
    countries = scope_to_user(Country.objects.active().select_related("config"), user, country_field="pk")
    context = {
        "has_role": user.is_lep_admin or user.is_country_scoped,
        "is_lep_admin": user.is_lep_admin,
        "dashboard": consolidated_dashboard(countries) if countries.exists() else None,
        "recent_records": (
            scope_to_user(OperationalRecord.objects.select_related("country", "district", "program"), user)
            .order_by("-created_at")[:10]
        ),
    }
    return render(request, "core/dashboard.html", context)


class ThrottledLoginView(auth_views.LoginView):
    template_name = "registration/login.html"

    def post(self, request, *args, **kwargs):
        throttle = AuthRateThrottle()
        if not throttle.allow_request(request, self):
            return HttpResponse(
                "Too many sign-in attempts. Please wait a minute and try again.", status=429,
                headers={"Retry-After": str(int(throttle.wait() or 60))},
            )
        return super().post(request, *args, **kwargs)


def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        db_ok = True
    except Exception:  # pragma: no cover - exercised only when the DB is down
        db_ok = False
    payload = {"status": "ok" if db_ok else "degraded", "deployment": settings.DEPLOYMENT_NAME}
    return JsonResponse(payload, status=200 if db_ok else 503)
