"""Envio de texto pelo WhatsApp.

Evolution API: EVOLUTION_API_URL, EVOLUTION_API_KEY e EVOLUTION_INSTANCE (padrão: kaio).
Evolution Go: EVOLUTION_GO_URL e EVOLUTION_GO_API_KEY (lá, o token já define a instância).
"""
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


class EvolutionError(Exception):
    """A mensagem não foi enviada."""


class EvolutionTimeout(EvolutionError):
    """Sem resposta: a mensagem pode ou não ter sido enviada."""


def normalize_phone(phone: str) -> str:
    number = re.sub(r"\D", "", phone)
    if len(number) in (10, 11):
        number = f"55{number}"
    if not 12 <= len(number) <= 15:
        raise EvolutionError("Telefone inválido para envio no WhatsApp.")
    return number


def _target() -> tuple[str, str]:
    url, key = os.environ.get("EVOLUTION_API_URL", "").rstrip("/"), os.environ.get("EVOLUTION_API_KEY", "")
    if url and key:
        instance = os.environ.get("EVOLUTION_INSTANCE", "") or "kaio"
        return f"{url}/message/sendText/{quote(instance, safe='')}", key
    url, key = os.environ.get("EVOLUTION_GO_URL", "").rstrip("/"), os.environ.get("EVOLUTION_GO_API_KEY", "")
    if url and key:
        return f"{url}/send/text", key
    raise EvolutionError("WhatsApp não configurado: defina EVOLUTION_API_URL e EVOLUTION_API_KEY no servidor.")


def send_text(phone: str, text: str) -> None:
    endpoint, key = _target()
    request = Request(
        endpoint,
        data=json.dumps({"number": normalize_phone(phone), "text": text}).encode(),
        headers={"Content-Type": "application/json", "apikey": key},
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            response.read()
    except HTTPError as error:
        details = error.read().decode(errors="replace")
        raise EvolutionError(f"A Evolution respondeu {error.code}: {details[:300]}") from error
    except TimeoutError as error:
        raise EvolutionTimeout("A Evolution não respondeu a tempo. A mensagem pode ter sido enviada.") from error
    except URLError as error:
        if isinstance(error.reason, TimeoutError):
            raise EvolutionTimeout("A Evolution não respondeu a tempo. A mensagem pode ter sido enviada.") from error
        raise EvolutionError(f"Não foi possível acessar a Evolution: {error.reason}") from error
    except OSError as error:
        raise EvolutionTimeout("A conexão com a Evolution caiu. A mensagem pode ter sido enviada.") from error
