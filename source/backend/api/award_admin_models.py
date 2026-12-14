from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models


class AcademicDepartment(models.Model):
    institution = models.ForeignKey("api.Institution", on_delete=models.PROTECT)
    code = models.CharField(max_length=32, validators=[RegexValidator(r"\A[A-Z0-9][A-Z0-9_-]*\Z")])
    name = models.CharField(max_length=200)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["institution", "code"], name="department_institution_code")]

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        self.full_clean()
        return super().save(*args, **kwargs)


class CourseOfferingDepartment(models.Model):
    offering = models.OneToOneField("api.CourseOffering", on_delete=models.PROTECT, related_name="department_link")
    department = models.ForeignKey(AcademicDepartment, on_delete=models.PROTECT)

    def clean(self):
        if self.offering_id and self.department_id and (
            self.offering.academic_term.institution_id != self.department.institution_id
        ):
            raise ValidationError("The department and offering must belong to the same institution.")

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)
