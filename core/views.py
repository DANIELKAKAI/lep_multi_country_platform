from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render


@login_required
def dashboard(request):
    # Placeholder values only. Replace these with data from your own models.
    context = {
        "countries": [
            {"name": "Kenya", "beneficiaries": 120},
            {"name": "Rwanda", "beneficiaries": 85},
            {"name": "Uganda", "beneficiaries": 95},
        ]
    }
    return render(request, "core/dashboard.html", context)


def health(request):
    return JsonResponse({"status": "ok"})
