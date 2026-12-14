"""Explicit onboarding boundaries for opt-in V3 institutions."""
from django.db import models


class InstitutionOnboarding(models.Model):
    institution = models.OneToOneField("api.Institution", on_delete=models.PROTECT)
    bootstrapped_at = models.DateTimeField(auto_now_add=True)


class InstitutionManagedAccount(models.Model):
    membership = models.OneToOneField("api.InstitutionMembership", on_delete=models.PROTECT)
    provisioned_at = models.DateTimeField(auto_now_add=True)
