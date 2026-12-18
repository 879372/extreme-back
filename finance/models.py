import calendar
import hashlib
import secrets
import uuid
from datetime import date, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class Origin(models.TextChoices):
    PANEL = "painel", "Painel"
    API = "api", "API"


class Entry(models.Model):
    """Receita ou despesa. Enquanto está pendente, é uma conta a receber ou a pagar."""

    class Kind(models.TextChoices):
        INCOME = "receita", "Receita"
        EXPENSE = "despesa", "Despesa"

    class Status(models.TextChoices):
        PENDING = "pendente", "Pendente"
        PAID = "pago", "Pago"

    class Recurrence(models.TextChoices):
        NONE = "nenhuma", "Não repete"
        WEEKLY = "semanal", "Toda semana"
        MONTHLY = "mensal", "Todo mês"
        YEARLY = "anual", "Todo ano"

    kind = models.CharField("tipo", max_length=10, choices=Kind.choices)
    description = models.CharField("descrição", max_length=200)
    amount = models.DecimalField("valor", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    category = models.CharField("categoria", max_length=60, blank=True, default="")
    due_date = models.DateField("vencimento")
    status = models.CharField("situação", max_length=10, choices=Status.choices, default=Status.PENDING)
    paid_on = models.DateField("pago em", null=True, blank=True)
    recurrence = models.CharField("repetição", max_length=10, choices=Recurrence.choices, default=Recurrence.NONE)
    remind_days_before = models.PositiveSmallIntegerField("lembrar quantos dias antes", default=3, validators=[MaxValueValidator(60)])
    notes = models.TextField("observações", blank=True, default="")
    external_id = models.CharField("id externo", max_length=120, unique=True, null=True, blank=True)
    origin = models.CharField("origem", max_length=10, choices=Origin.choices, default=Origin.PANEL, editable=False)
    series = models.UUIDField(default=uuid.uuid4, editable=False)
    anchor_day = models.PositiveSmallIntegerField(null=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_date", "id"]
        verbose_name = "lançamento"
        verbose_name_plural = "lançamentos"
        indexes = [models.Index(fields=["status", "due_date"]), models.Index(fields=["paid_on"])]
        constraints = [models.UniqueConstraint(fields=["series", "due_date"], name="unique_entry_series_due_date")]

    def __str__(self):
        return f"{self.description} — {self.amount}"

    def next_due_date(self):
        if self.recurrence == self.Recurrence.WEEKLY:
            return self.due_date + timedelta(days=7)
        if self.recurrence == self.Recurrence.MONTHLY:
            month_index = self.due_date.year * 12 + self.due_date.month
        elif self.recurrence == self.Recurrence.YEARLY:
            month_index = self.due_date.year * 12 + self.due_date.month - 1 + 12
        else:
            return None
        year, month = divmod(month_index, 12)
        month += 1
        # O dia original é preservado: 31/jan -> 28/fev -> 31/mar.
        day = min(self.anchor_day or self.due_date.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)

    def create_next(self):
        due = self.next_due_date()
        if not due:
            return None
        following, _ = Entry.objects.get_or_create(
            series=self.series,
            due_date=due,
            defaults={
                "kind": self.kind, "description": self.description, "amount": self.amount,
                "category": self.category, "recurrence": self.recurrence, "notes": self.notes,
                "remind_days_before": self.remind_days_before, "origin": self.origin, "anchor_day": self.anchor_day,
            },
        )
        return following


class Appointment(models.Model):
    title = models.CharField("título", max_length=200)
    starts_at = models.DateTimeField("início")
    ends_at = models.DateTimeField("fim", null=True, blank=True)
    location = models.CharField("local ou link", max_length=300, blank=True, default="")
    notes = models.TextField("observações", blank=True, default="")
    client = models.ForeignKey("clients.Client", verbose_name="cliente", null=True, blank=True, on_delete=models.SET_NULL, related_name="appointments")
    remind_minutes_before = models.PositiveIntegerField("lembrar quantos minutos antes", default=60, validators=[MaxValueValidator(43200)])
    done = models.BooleanField("concluído", default=False)
    external_id = models.CharField("id externo", max_length=120, unique=True, null=True, blank=True)
    origin = models.CharField("origem", max_length=10, choices=Origin.choices, default=Origin.PANEL, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["starts_at", "id"]
        verbose_name = "compromisso"
        verbose_name_plural = "compromissos"

    def __str__(self):
        return self.title


class Message(models.Model):
    """Mensagem de WhatsApp enviada pela Evolution. Fica registrada mesmo quando falha."""

    class Status(models.TextChoices):
        SENDING = "enviando", "Enviando"
        SENT = "enviada", "Enviada"
        FAILED = "falhou", "Falhou"
        UNKNOWN = "sem_confirmacao", "Sem confirmação"

    phone = models.CharField("telefone", max_length=30)
    text = models.TextField("texto", max_length=4096)
    client = models.ForeignKey("clients.Client", verbose_name="cliente", null=True, blank=True, on_delete=models.SET_NULL, related_name="messages")
    status = models.CharField("situação", max_length=20, choices=Status.choices, default=Status.SENDING, editable=False)
    error = models.TextField("erro", blank=True, default="", editable=False)
    external_id = models.CharField("id externo", max_length=120, unique=True, null=True, blank=True)
    origin = models.CharField("origem", max_length=10, choices=Origin.choices, default=Origin.PANEL, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "mensagem"
        verbose_name_plural = "mensagens"

    def __str__(self):
        return f"{self.phone} ({self.status})"


class ApiKey(models.Model):
    """Token de integração. Só o hash é guardado: o valor aparece uma única vez, na criação."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField("nome", max_length=80)
    prefix = models.CharField(max_length=16, editable=False)
    key_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "token de API"
        verbose_name_plural = "tokens de API"

    def __str__(self):
        return f"{self.name} ({self.prefix}…)"

    @staticmethod
    def hash(raw):
        return hashlib.sha256(raw.encode()).hexdigest()

    @classmethod
    def issue(cls, user, name):
        raw = f"kbz_{secrets.token_urlsafe(32)}"
        return cls.objects.create(user=user, name=name, prefix=raw[:10], key_hash=cls.hash(raw)), raw

    def touch(self):
        now = timezone.now()
        if not self.last_used_at or now - self.last_used_at > timedelta(minutes=1):
            ApiKey.objects.filter(pk=self.pk).update(last_used_at=now)
