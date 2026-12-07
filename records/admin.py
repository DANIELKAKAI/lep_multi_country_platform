from django.contrib import admin

from .models import AuditEvent, OperationalRecord


@admin.register(OperationalRecord)
class OperationalRecordAdmin(admin.ModelAdmin):
    list_display = ("beneficiary_reference", "country", "district", "program", "status", "registration_date")
    list_filter = ("country", "status", "program")
    search_fields = ("beneficiary_reference",)
    list_select_related = ("country", "district", "program")
    readonly_fields = ("created_by", "updated_by", "created_at", "updated_at")
    date_hierarchy = "registration_date"


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    """Read-only: the audit trail must not be editable, even by superusers."""

    list_display = ("occurred_at", "action", "actor", "country", "target_type", "target_id")
    list_filter = ("action", "country")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
