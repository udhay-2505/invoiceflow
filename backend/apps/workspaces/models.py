"""Workspace: the business that owns all data."""

import uuid

from django.db import models


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    legal_name = models.CharField(max_length=255, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    address = models.TextField(blank=True)
    base_currency = models.CharField(max_length=3, default="INR")
    timezone = models.CharField(max_length=100, default="Asia/Kolkata")
    reminder_window_days = models.IntegerField(default=7)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspaces"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(reminder_window_days__gt=0),
                name="workspace_reminder_window_days_gt_0",
            ),
        ]

    def __str__(self) -> str:
        return self.name
