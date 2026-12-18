import json
from datetime import date, timedelta
from unittest.mock import patch
from urllib.error import URLError

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from clients.models import Charge, Client

from .models import ApiKey, Entry, Message


@override_settings(SECURE_SSL_REDIRECT=False)
class Base(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("kaio", password="senha-de-teste")
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {Token.objects.create(user=self.user).key}")
        self.key, raw = ApiKey.issue(self.user, "Muse")
        self.muse = APIClient()
        self.muse.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.today = timezone.localdate()

    def entry(self, api=None, **data):
        body = {"kind": "despesa", "description": "Internet", "amount": "100.00", "due_date": str(self.today), **data}
        return (api or self.client).post("/api/entries/", body, format="json")


class TokenTests(Base):
    def test_created_once_and_revoked(self):
        created = self.client.post("/api/api-keys/", {"name": "Outro"}, format="json")
        token = created.data["token"]
        self.assertTrue(token.startswith("kbz_"))
        self.assertNotIn("token", self.client.get("/api/api-keys/").data[0])
        self.assertFalse(ApiKey.objects.filter(key_hash=token).exists())
        other = APIClient()
        other.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(other.get("/api/entries/").status_code, 200)
        self.client.delete(f"/api/api-keys/{created.data['id']}/")
        self.assertEqual(other.get("/api/entries/").status_code, 401)

    def test_limits(self):
        entry = self.entry(self.muse).data
        self.assertEqual(entry["origin"], "api")
        self.assertEqual(self.muse.delete(f"/api/entries/{entry['id']}/").status_code, 403)
        self.assertEqual(self.muse.get("/api/api-keys/").status_code, 403)
        self.assertEqual(self.muse.post("/api/api-keys/", {"name": "x"}, format="json").status_code, 403)
        self.assertEqual(self.muse.get("/api/billing-settings/").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/entries/{entry['id']}/").status_code, 204)

    def test_anonymous_is_blocked(self):
        for path in ("entries", "appointments", "summary", "reminders", "categories", "api-keys", "clients", "charges", "messages"):
            self.assertEqual(APIClient().get(f"/api/{path}/").status_code, 401, path)


class EntryTests(Base):
    def test_external_id_does_not_duplicate(self):
        first = self.entry(self.muse, external_id="muse-1")
        second = self.entry(self.muse, external_id="muse-1")
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(Entry.objects.count(), 1)

    def test_blank_external_id_can_repeat(self):
        self.assertEqual(self.entry(external_id="").status_code, 201)
        self.assertEqual(self.entry(external_id="").status_code, 201)

    def test_rejects_zero_and_negative(self):
        for amount in ("0", "-5"):
            self.assertEqual(self.entry(amount=amount).status_code, 400)

    def test_category_reuses_existing_spelling(self):
        self.assertEqual(self.entry(category="moradia").data["category"], "Moradia")

    def test_monthly_recurrence_keeps_original_day(self):
        entry = self.entry(due_date="2027-01-31", recurrence="mensal").data
        for expected in (date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)):
            self.client.post(f"/api/entries/{entry['id']}/pay/", {}, format="json")
            following = Entry.objects.get(status="pendente")
            self.assertEqual(following.due_date, expected)
            entry = {"id": following.id}

    def test_paying_twice_creates_one_next(self):
        entry = self.entry(recurrence="anual", due_date="2028-02-29").data
        for _ in range(2):
            self.client.post(f"/api/entries/{entry['id']}/pay/", {}, format="json")
        self.assertEqual(Entry.objects.get(status="pendente").due_date, date(2029, 2, 28))

    def test_reopen_clears_payment(self):
        entry = self.entry(status="pago").data
        self.assertEqual(entry["paid_on"], str(self.today))
        self.assertIsNone(self.client.patch(f"/api/entries/{entry['id']}/", {"status": "pendente"}, format="json").data["paid_on"])

    def test_bad_month(self):
        self.assertEqual(self.client.get("/api/entries/?month=2027-13").status_code, 400)
        self.assertEqual(self.client.get("/api/summary/?month=abc").status_code, 400)


class SummaryTests(Base):
    def test_totals_include_client_charges(self):
        client = Client.objects.create(full_name="Ana", company="Loja", phone="1", service="Sistema", status="Ativo", monthly_value=300, billing_day=31)
        Charge.objects.create(client=client, due_date=self.today, amount=300, status="Pago")
        self.entry(kind="receita", amount="200", status="pago")
        self.entry(amount="120", status="pago", category="Moradia")
        self.entry(amount="80")
        data = self.client.get("/api/summary/").data
        self.assertEqual([data[k] for k in ("received", "paid", "to_pay", "balance", "expected_balance")], ["500.00", "120.00", "80.00", "380.00", "300.00"])
        self.assertEqual(len(data["history"]), 6)
        self.assertEqual(data["history"][-1]["income"], "500.00")

    def test_generate_charges_is_repeatable(self):
        Client.objects.create(full_name="Ana", company="Loja", phone="1", service="Sistema", status="Ativo", monthly_value=300, billing_day=31)
        Client.objects.create(full_name="Bia", company="Pausada", phone="1", service="Sistema", status="Pausado", monthly_value=300, billing_day=5)
        first = self.client.post("/api/charges/generate/", {"month": "2027-02"}, format="json")
        self.assertEqual([c["due_date"] for c in first.data], ["2027-02-28"])
        self.assertEqual(self.client.post("/api/charges/generate/", {"month": "2027-02"}, format="json").data, [])


class ReminderTests(Base):
    def test_respects_each_lead_time(self):
        self.entry(description="Atrasada", due_date=str(self.today - timedelta(days=2)))
        self.entry(description="Longe", due_date=str(self.today + timedelta(days=10)))
        self.entry(description="Cedo", due_date=str(self.today + timedelta(days=10)), remind_days_before=15)
        self.assertEqual([r["title"] for r in self.muse.get("/api/reminders/").data], ["Atrasada", "Cedo"])
        self.assertEqual(len(self.muse.get("/api/reminders/?days=10").data), 3)
        self.assertEqual(self.muse.get("/api/reminders/?days=x").status_code, 400)

    def test_end_before_start_is_rejected(self):
        body = {"title": "x", "starts_at": "2027-01-10T10:00:00-03:00", "ends_at": "2027-01-10T09:00:00-03:00"}
        self.assertEqual(self.muse.post("/api/appointments/", body, format="json").status_code, 400)


EVOLUTION = {"EVOLUTION_API_URL": "https://evo.test/", "EVOLUTION_API_KEY": "chave", "EVOLUTION_INSTANCE": ""}


@patch.dict("os.environ", EVOLUTION)
class MessageTests(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def send(self, **data):
        return self.muse.post("/api/messages/", {"phone": "(84) 99999-0000", "text": "Oi", **data}, format="json")

    @patch("clients.evolution.urlopen")
    def test_sends_through_kaio_instance(self, urlopen):
        response = self.send(external_id="m1")
        self.assertEqual((response.status_code, response.data["status"], response.data["origin"]), (201, "enviada", "api"))
        request = urlopen.call_args[0][0]
        self.assertEqual(request.full_url, "https://evo.test/message/sendText/kaio")
        self.assertEqual(request.get_header("Apikey"), "chave")
        self.assertEqual(json.loads(request.data), {"number": "5584999990000", "text": "Oi"})

    @patch("clients.evolution.urlopen")
    def test_same_external_id_sends_once(self, urlopen):
        self.assertEqual([self.send(external_id="m1").status_code for _ in range(2)], [201, 200])
        urlopen.assert_called_once()

    def test_failure_can_retry_but_timeout_cannot(self):
        with patch("clients.evolution.urlopen", side_effect=URLError("recusada")):
            response = self.send(external_id="m1")
        self.assertEqual((response.status_code, response.data["status"]), (502, "falhou"))
        with patch("clients.evolution.urlopen", side_effect=TimeoutError()):
            response = self.send(external_id="m1")
        self.assertEqual((response.status_code, response.data["status"]), (502, "sem_confirmacao"))
        with patch("clients.evolution.urlopen") as urlopen:
            self.assertEqual(self.send(external_id="m1").status_code, 200)
            urlopen.assert_not_called()
        self.assertEqual(Message.objects.count(), 1)

    @patch("clients.evolution.urlopen")
    def test_uses_client_phone_and_validates(self, urlopen):
        client = Client.objects.create(full_name="Ana", company="Loja", phone="(84) 98888-0000", service="Sistema")
        response = self.muse.post("/api/messages/", {"client": client.id, "text": "Oi"}, format="json")
        self.assertEqual((response.status_code, response.data["phone"]), (201, "5584988880000"))
        self.assertEqual(self.muse.post("/api/messages/", {"text": "Oi"}, format="json").status_code, 400)
        self.assertEqual(self.send(phone="123").status_code, 400)
        self.assertEqual(self.send(text="").status_code, 400)
        urlopen.assert_called_once()

    @patch("clients.evolution.urlopen")
    def test_rate_limit(self, urlopen):
        codes = [self.send().status_code for _ in range(21)]
        self.assertEqual((codes.count(201), codes[-1]), (20, 429))
        self.assertEqual(self.muse.get("/api/messages/").status_code, 200)

    def test_not_configured(self):
        with patch.dict("os.environ", {"EVOLUTION_API_URL": "", "EVOLUTION_GO_URL": ""}):
            response = self.send()
        self.assertEqual(response.status_code, 502)
        self.assertIn("não configurado", response.data["error"])


class SchemaTests(Base):
    def test_public_and_hides_private_endpoints(self):
        response = APIClient().get("/api/schema/?format=json")
        self.assertEqual(response.status_code, 200)
        paths = response.json()["paths"]
        self.assertIn("/api/entries/", paths)
        self.assertNotIn("/api/api-keys/", paths)
        self.assertNotIn("/api/billing-settings/", paths)
        self.assertFalse(any("delete" in methods for methods in paths.values()))
        self.assertEqual(APIClient().get("/api/docs/").status_code, 200)
