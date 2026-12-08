"""Record use-cases. Views stay thin; business rules live here."""
from __future__ import annotations

import logging

from django.db import IntegrityError, transaction

from countries.customization import clean_extra_data

from .models import AuditEvent, OperationalRecord
from .workflows import get_workflow

audit_log = logging.getLogger("lep.audit")


class DuplicateRecord(Exception):
    """Raised when (country, beneficiary_reference) already exists."""


def _client_ip(request) -> str | None:
    return request.META.get("REMOTE_ADDR") if request is not None else None


def _audit(*, action, actor, record, metadata, request=None):
    AuditEvent.objects.create(
        action=action,
        actor=actor,
        country_id=record.country_id,
        target_type="record",
        target_id=str(record.pk),
        metadata=metadata,
        ip_address=_client_ip(request),
    )
    audit_log.info("%s record=%s country=%s actor=%s", action, record.pk, record.country_id, actor.pk)


def create_record(*, actor, country, data: dict, request=None) -> OperationalRecord:
    """Create a record in ``country`` applying that country's workflow."""
    workflow = get_workflow(country.get_config().workflow_key)
    workflow.validate_new_record(extra_data=data.get("extra_data", {}))

    record = OperationalRecord(
        country=country,
        status=workflow.initial_status,
        created_by=actor,
        updated_by=actor,
        **data,
    )
    try:
        with transaction.atomic():
            record.save()
            _audit(
                action=AuditEvent.Action.RECORD_CREATED, actor=actor, record=record, request=request,
                metadata={"status": record.status, "program_id": record.program_id},
            )
    except IntegrityError as exc:
        # Lost a race with a concurrent create of the same reference.
        raise DuplicateRecord() from exc
    return record


def transition_record(*, actor, record_id, queryset, target: str, note: str = "", extra_data=None, request=None):
    """Move a record to ``target`` under row lock, validating against the workflow."""
    with transaction.atomic():
        # of=("self",): lock only the record row (Postgres rejects locking nullable outer joins).
        record = queryset.select_for_update(of=("self",)).get(pk=record_id)
        config = record.country.get_config()
        merged = dict(record.extra_data)
        if extra_data:
            merged.update(extra_data)
            merged = clean_extra_data(config.custom_fields, merged)

        workflow = get_workflow(config.workflow_key)
        workflow.validate_transition(current=record.status, target=target, user=actor, extra_data=merged)

        previous = record.status
        record.status = target
        record.extra_data = merged
        record.updated_by = actor
        record.save(update_fields=["status", "extra_data", "updated_by", "updated_at"])
        _audit(
            action=AuditEvent.Action.RECORD_STATUS_CHANGED, actor=actor, record=record, request=request,
            metadata={"from": previous, "to": target, "note": note[:500]},
        )
    return record
