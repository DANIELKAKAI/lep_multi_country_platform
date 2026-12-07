"""Role-based permission classes.

Object-level *country* isolation is handled by queryset scoping
(core.tenancy). These classes answer the orthogonal question "may this
role perform this kind of action at all?".
"""
from rest_framework.permissions import SAFE_METHODS, BasePermission


class HasPlatformRole(BasePermission):
    """Authenticated *and* assigned a role. Unassigned accounts get 403."""

    message = "Your account has not been assigned a role. Contact an administrator."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_lep_admin or user.is_country_scoped))


class IsLEPAdmin(BasePermission):
    message = "Only LEP Administrators can access consolidated cross-country data."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_lep_admin)


class IsLEPOrCountryAdmin(BasePermission):
    message = "Only administrators can manage users."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_lep_admin or user.is_country_admin))


class RecordAccess(BasePermission):
    """Read: any role (scoped). Write: country staff only.

    LEP Administrators are deliberately read-only on operational records:
    HQ monitors, countries own and maintain their data (least privilege,
    and a clear accountability line for every record change).
    """

    message = "LEP Administrators have read-only access to operational records."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user.is_country_scoped)
