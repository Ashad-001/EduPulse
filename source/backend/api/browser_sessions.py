"""Cookie transport for refresh tokens; ordinary APIs still require bearer access."""
import hashlib
from datetime import datetime, timezone as dt_timezone
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token, rotate_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework.authentication import CSRFCheck
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import TokenObtainSerializer
from rest_framework_simplejwt.tokens import RefreshToken, TokenError

from .browser_session_models import BrowserRefreshSession
from .serializers import UserSerializer

COOKIE = 'edupulse_refresh'
COOKIE_PATH = '/api/auth/'


def refresh_cookie_name():
    return getattr(settings, 'BROWSER_REFRESH_COOKIE_NAME', COOKIE)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def private(response):
    response['Cache-Control'] = 'private, no-store'
    return response


@ensure_csrf_cookie
def csrf_token(request):
    return private(JsonResponse({'csrfToken': get_token(request)}))


def enforce_csrf(request):
    check = CSRFCheck(lambda request: None)
    check.process_request(request)
    if check.process_view(request, None, (), {}):
        raise PermissionDenied('CSRF verification failed. Reload and try again.')


def cookie_token(request):
    try:
        token = RefreshToken(request.COOKIES.get(refresh_cookie_name(), ''))
        UUID(str(token['sid']))
        return token
    except (TokenError, KeyError, ValueError, TypeError):
        raise AuthenticationFailed('Refresh session unavailable. Sign in again.')


def set_cookie(response, token):
    response.set_cookie(refresh_cookie_name(), str(token), max_age=max(0, int(token['exp'] - timezone.now().timestamp())),
                        path=COOKIE_PATH, secure=getattr(settings, 'BROWSER_REFRESH_COOKIE_SECURE', True),
                        httponly=True, samesite='Lax')
    return response


def _lock_refresh_session(session_id, user_id):
    scoped_mysql = connection.vendor == "mysql" and (
        getattr(settings, "STUDENT_SHOWCASE", False) or getattr(settings, "INTEGRATED_BROWSER_SESSION_LOCKS", False)
        or getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False)
    )
    if not scoped_mysql:
        row = BrowserRefreshSession.objects.select_for_update().select_related("user").filter(
            pk=session_id, user_id=user_id,
        ).first()
        return (row, row.user.password, row.user.is_active) if row else (None, None, False)

    # Probe the exact session first and join its account by PK. Refresh retains
    # an exclusive session lock and a shared account lock through rotation.
    # Login and logout update session state without taking a user write lock.
    model = BrowserRefreshSession
    user_model = model._meta.get_field("user").remote_field.model
    session_table = connection.ops.quote_name(model._meta.db_table)
    user_table = connection.ops.quote_name(user_model._meta.db_table)
    database_id = model._meta.pk.get_db_prep_value(session_id, connection)
    join = "STRAIGHT_JOIN" if (getattr(settings, "INTEGRATED_BROWSER_SESSION_LOCKS", False)
                              or getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False)) else "INNER JOIN"
    rows = model.objects.raw(
        f"""SELECT refresh_row.*, account_row.password AS refresh_password,
                   account_row.is_active AS refresh_user_active
            FROM {session_table} AS refresh_row
            {join} {user_table} AS account_row ON account_row.id = refresh_row.user_id
            WHERE refresh_row.id = %s AND refresh_row.user_id = %s
            LIMIT 1 FOR UPDATE OF refresh_row FOR SHARE OF account_row""",
        [database_id, user_id],
    )
    row = next(iter(rows), None)
    return (row, row.refresh_password, row.refresh_user_active) if row else (None, None, False)


class CookieOperation(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get_authenticate_header(self, request):
        return JWTAuthentication().authenticate_header(request)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        enforce_csrf(request._request)

    def finalize_response(self, request, response, *args, **kwargs):
        return private(super().finalize_response(request, response, *args, **kwargs))

    def empty_body(self, request):
        if request.data:
            raise ValidationError('This endpoint accepts an empty body only.')


@method_decorator(ensure_csrf_cookie, name='dispatch')
class BrowserLoginView(CookieOperation):
    def post(self, request):
        serializer = TokenObtainSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = serializer.user
        if not user.is_active:
            raise AuthenticationFailed('No active account found with the given credentials')
        with transaction.atomic():
            try:
                previous = cookie_token(request)
            except AuthenticationFailed:
                previous = None
            if previous:
                BrowserRefreshSession.objects.filter(pk=previous['sid'], user_id=previous['user_id'], revoked_at=None).update(revoked_at=timezone.now())
            if getattr(settings, "INSTITUTION_ONBOARDING_ENABLED", False):
                from .models import InstitutionManagedAccount, User
                from .services.integrations import share_row

                if InstitutionManagedAccount.objects.filter(membership__user_id=user.pk).exists():
                    share_row(User, user.pk)
                    if not User.objects.filter(pk=user.pk, password=user.password, is_active=True).exists():
                        raise AuthenticationFailed("No active account found with the given credentials")
            token = RefreshToken.for_user(user)
            row = BrowserRefreshSession.objects.create(user=user, current_jti_hash=digest(token['jti']),
                    auth_hash=digest(user.password), expires_at=datetime.fromtimestamp(token['exp'], dt_timezone.utc))
            token['sid'] = str(row.pk)
        rotate_token(request._request)
        return set_cookie(Response({'access': str(token.access_token), 'user': UserSerializer(user, context={'request': request}).data}), token)


class BrowserRefreshView(CookieOperation):
    def post(self, request):
        self.empty_body(request)
        token = cookie_token(request)
        accepted = False
        with transaction.atomic():
            row, password_hash, active = _lock_refresh_session(UUID(str(token['sid'])), token['user_id'])
            now = timezone.now()
            if row and row.revoked_at is None:
                old_hash = digest(token['jti'])
                if row.expires_at <= now or not active or row.auth_hash != digest(password_hash) or row.current_jti_hash != old_hash:
                    BrowserRefreshSession.objects.filter(pk=row.pk, revoked_at=None).update(revoked_at=now)
                else:
                    token.set_jti()
                    accepted = BrowserRefreshSession.objects.filter(pk=row.pk, revoked_at=None, current_jti_hash=old_hash).update(current_jti_hash=digest(token['jti'])) == 1
                    if not accepted:
                        BrowserRefreshSession.objects.filter(pk=row.pk, revoked_at=None).update(revoked_at=now)
        # Raise after commit: replay revocation must survive the failed request.
        if not accepted:
            raise AuthenticationFailed('Refresh session unavailable. Sign in again.')
        return set_cookie(Response({'access': str(token.access_token)}), token)


@method_decorator(ensure_csrf_cookie, name='dispatch')
class BrowserLogoutView(CookieOperation):
    def post(self, request):
        self.empty_body(request)
        try:
            token = cookie_token(request)
        except AuthenticationFailed:
            token = None
        if token:
            BrowserRefreshSession.objects.filter(pk=token['sid'], user_id=token['user_id'], revoked_at=None).update(revoked_at=timezone.now())
        rotate_token(request._request)
        response = Response(status=204)
        response.delete_cookie(refresh_cookie_name(), path=COOKIE_PATH, samesite='Lax')
        return response
