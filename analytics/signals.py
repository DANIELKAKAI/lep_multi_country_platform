from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from records.models import OperationalRecord

from . import cache


@receiver(post_save, sender=OperationalRecord)
@receiver(post_delete, sender=OperationalRecord)
def invalidate_country_stats(sender, instance, **kwargs):
    cache.bump(instance.country_id)
