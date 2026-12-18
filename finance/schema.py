from drf_spectacular.extensions import OpenApiAuthenticationExtension


class ApiKeyScheme(OpenApiAuthenticationExtension):
    target_class = "finance.auth.ApiKeyAuthentication"
    name = "TokenDeAPI"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "description": "Token criado no painel em Configurações. Envie no cabeçalho `Authorization: Bearer kbz_...`.",
        }


PRIVATE_PREFIXES = ("/api/auth/", "/api/api-keys/", "/api/billing-settings/", "/api/schema/", "/api/docs/")


def only_integration_endpoints(endpoints):
    """O Swagger mostra só o que um token de integração pode usar."""
    return [e for e in endpoints if not e[0].startswith(PRIVATE_PREFIXES) and e[2] != "DELETE"]
