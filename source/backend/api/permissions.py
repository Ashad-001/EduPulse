from __future__ import annotations

from rest_framework.permissions import BasePermission, SAFE_METHODS


class IsAdmin(BasePermission):
    def has_permission(self, request, view):  # type: ignore[override]
        return bool(request.user and request.user.is_authenticated and getattr(request.user, "is_admin", lambda: False)())


class IsOwnerOrAdmin(BasePermission):
    def has_object_permission(self, request, view, obj):  # type: ignore[override]
        user = request.user
        if not user or not user.is_authenticated:
            return False
        if getattr(user, "is_admin", lambda: False)():
            return True
        owner = getattr(obj, "created_by", None) or getattr(obj, "owner", None) or getattr(obj, "uploaded_by", None)
        return owner == user

    def has_permission(self, request, view):  # type: ignore[override]
        if request.method in SAFE_METHODS:
            return request.user and request.user.is_authenticated
        return request.user and request.user.is_authenticated
