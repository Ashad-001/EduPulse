from django.contrib import admin
from django.contrib.auth import get_user_model
from django import forms
from django.db import models
from django.forms import FileInput

from .models import DatasetUpload, Prediction, StudentProfile
from .services.ml import FEATURE_COLUMNS, TARGET_COLUMN
from .services.upload_validation import validate_csv, validate_photo

User = get_user_model()


class UserUploadForm(forms.ModelForm):
    photo = forms.FileField(required=False, widget=FileInput)

    def clean_photo(self):
        photo = self.cleaned_data["photo"]
        return validate_photo(photo) if "photo" in self.changed_data and photo else photo


class DatasetUploadForm(forms.ModelForm):
    def clean_dataset(self):
        dataset = self.cleaned_data["dataset"]
        if "dataset" in self.changed_data and dataset:
            return validate_csv(dataset, required=[*FEATURE_COLUMNS, TARGET_COLUMN], training=True)
        return dataset


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    form = UserUploadForm
    formfield_overrides = {models.ImageField: {"widget": FileInput}}
    list_display = ("username", "email", "role", "is_active")
    list_filter = ("role", "is_active")
    search_fields = ("username", "email", "first_name", "last_name")


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "department", "subjects")
    search_fields = ("user__username", "department")


@admin.register(Prediction)
class PredictionAdmin(admin.ModelAdmin):
    list_display = ("created_by", "predicted_grade", "predicted_score", "confidence", "created_at")
    list_filter = ("predicted_grade", "created_at")
    search_fields = ("created_by__username",)


@admin.register(DatasetUpload)
class DatasetUploadAdmin(admin.ModelAdmin):
    form = DatasetUploadForm
    formfield_overrides = {models.FileField: {"widget": FileInput}}
    list_display = ("uploaded_by", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("uploaded_by__username",)
