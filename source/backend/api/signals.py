"""No automatic account provisioning.

Migrations and application startup must never create privileged users.
Operators provision administrators explicitly with create_app_admin.
"""
