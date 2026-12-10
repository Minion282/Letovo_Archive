"""One durable reaction per account and work, independent of its versions."""
from django.conf import settings
from django.db import models


class WorkLike(models.Model):
    work = models.ForeignKey('research.Work', on_delete=models.CASCADE, related_name='likes')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='work_likes')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['work', 'user'], name='one_like_per_work_user')]

