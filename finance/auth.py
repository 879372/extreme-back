from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.permissions import IsAuthenticated

from .models import ApiKey


class ApiKeyAuthentication(BaseAuthentication):
    """Aceita `Authorization: Bearer kbz_...`. Outros tokens seguem para o login do painel."""

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() not in (b"bearer", b"token") or not parts[1].startswith(b"kbz_"):
            return None
        raw = parts[1].decode("ascii", errors="replace")
        key = ApiKey.objects.select_related("user").filter(key_hash=ApiKey.hash(raw), user__is_active=True).first()
        if not key:
            raise exceptions.AuthenticationFailed("Token de API inválido ou revogado.")
        key.touch()
        return key.user, key

    def authenticate_header(self, request):
        return "Bearer"


class PanelOrSafeApiKey(IsAuthenticated):
    """Tokens de integração consultam, cadastram e editam, mas nunca excluem."""

    message = "Tokens de API não podem excluir registros. Faça isso pelo painel."

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        return not (isinstance(request.auth, ApiKey) and request.method == "DELETE")


class PanelOnly(IsAuthenticated):
    """Somente quem entrou no painel com usuário e senha."""

    message = "Disponível somente pelo painel."

    def has_permission(self, request, view):
        return super().has_permission(request, view) and not isinstance(request.auth, ApiKey)
