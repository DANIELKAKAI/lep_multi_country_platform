"""Mint a bearer token for a service account (central -> country node calls).

Run this on a *country node* to issue the token the central platform will
present. Store the output in the central platform's secret store under the
name configured on ``Country.api_credential_ref``.

Prototype note: in production this would be replaced by OAuth2
client-credentials (or mTLS) issuing short-lived tokens automatically; see
TECHNICAL_DECISIONS.md.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from rest_framework_simplejwt.tokens import AccessToken

from accounts.models import User


class Command(BaseCommand):
    help = "Issue an access token for an LEP-admin-role service account on this node."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--hours", type=int, default=24, help="Token lifetime (max 168).")

    def handle(self, *args, username, hours, **options):
        if not 1 <= hours <= 168:
            raise CommandError("--hours must be between 1 and 168.")
        try:
            user = User.objects.get(username=username, is_active=True)
        except User.DoesNotExist:
            raise CommandError(f"No active user '{username}'.") from None
        if not user.is_lep_admin:
            raise CommandError("Service accounts used for federation must have the LEP Administrator role.")
        token = AccessToken.for_user(user)
        token.set_exp(lifetime=timedelta(hours=hours))
        token["svc"] = True
        self.stdout.write(str(token))
