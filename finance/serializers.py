from django.utils import timezone
from rest_framework import serializers

from clients.evolution import EvolutionError, normalize_phone

from .models import ApiKey, Appointment, Entry, Message

DEFAULT_CATEGORIES = {
    "receita": ["Mensalidades", "Projetos", "Freelance", "Salário", "Outras receitas"],
    "despesa": ["Moradia", "Alimentação", "Transporte", "Saúde", "Lazer", "Educação", "Assinaturas", "Servidores e ferramentas", "Impostos", "Outras despesas"],
}


class ExternalIdMixin(serializers.Serializer):
    external_id = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=120,
        help_text="Identificador único gerado por quem integra. Repetir o mesmo valor devolve o registro que já existe, sem duplicar.",
    )

    def validate_external_id(self, value):
        value = value or None
        # Na criação, a view devolve o existente; aqui só barramos colisão na edição.
        if value and self.instance and type(self.instance).objects.filter(external_id=value).exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError("Já existe outro registro com este external_id.")
        return value


class EntrySerializer(ExternalIdMixin, serializers.ModelSerializer):
    overdue = serializers.SerializerMethodField(help_text="Verdadeiro se está pendente e já venceu.")

    class Meta:
        model = Entry
        fields = ["id", "kind", "description", "amount", "category", "due_date", "status", "paid_on", "recurrence", "remind_days_before", "notes", "external_id", "origin", "overdue", "created_at", "updated_at"]
        read_only_fields = ["origin"]
        extra_kwargs = {
            "kind": {"help_text": "`receita` para dinheiro que entra, `despesa` para dinheiro que sai."},
            "amount": {"help_text": "Valor em reais, sempre positivo. Ex.: \"149.90\"."},
            "category": {"help_text": "Texto livre. Consulte `GET /api/categories/` e prefira uma categoria já usada."},
            "due_date": {"help_text": "Vencimento, ou a data em que aconteceu se já foi pago (AAAA-MM-DD)."},
            "status": {"help_text": "`pendente` = conta em aberto; `pago` = já foi pago ou recebido. Padrão: `pendente`."},
            "paid_on": {"help_text": "Data do pagamento. Se vier vazia com status `pago`, usa o vencimento se ele já passou, senão hoje."},
            "recurrence": {"help_text": "Ao marcar como paga uma conta que repete, a próxima é criada sozinha."},
            "remind_days_before": {"help_text": "Quantos dias antes do vencimento o lembrete aparece. Padrão: 3."},
        }

    def get_overdue(self, obj) -> bool:
        return obj.status == Entry.Status.PENDING and obj.due_date < timezone.localdate()

    def validate_category(self, value):
        value = " ".join(value.split())
        known = [c for group in DEFAULT_CATEGORIES.values() for c in group]
        for name in known:
            if name.lower() == value.lower():
                return name
        return Entry.objects.filter(category__iexact=value).values_list("category", flat=True).first() or value

    def validate(self, attrs):
        def current(name):
            return attrs.get(name, getattr(self.instance, name, None))

        if current("status") == Entry.Status.PAID:
            if not current("paid_on"):
                attrs["paid_on"] = min(current("due_date"), timezone.localdate())
        else:
            attrs["paid_on"] = None
        if "due_date" in attrs and (not self.instance or self.instance.due_date != attrs["due_date"]):
            if self.instance and Entry.objects.filter(series=self.instance.series, due_date=attrs["due_date"]).exclude(pk=self.instance.pk).exists():
                raise serializers.ValidationError({"due_date": "Já existe outra conta desta repetição nesta data."})
            attrs["anchor_day"] = attrs["due_date"].day
        return attrs


class AppointmentSerializer(ExternalIdMixin, serializers.ModelSerializer):
    client_company = serializers.CharField(source="client.company", read_only=True, default=None, allow_null=True)

    class Meta:
        model = Appointment
        fields = ["id", "title", "starts_at", "ends_at", "location", "notes", "client", "client_company", "remind_minutes_before", "done", "external_id", "origin", "created_at", "updated_at"]
        read_only_fields = ["origin"]
        extra_kwargs = {
            "starts_at": {"help_text": "Data e hora com fuso. Ex.: `2027-01-15T14:00:00-03:00`. Sem fuso, vale o horário de Fortaleza."},
            "client": {"help_text": "Opcional. Id do cliente em `GET /api/clients/`."},
            "remind_minutes_before": {"help_text": "Minutos de antecedência do lembrete. Padrão: 60. Um dia = 1440."},
        }

    def validate(self, attrs):
        start = attrs.get("starts_at", getattr(self.instance, "starts_at", None))
        end = attrs.get("ends_at", getattr(self.instance, "ends_at", None))
        if end and start and end < start:
            raise serializers.ValidationError({"ends_at": "O fim precisa ser depois do início."})
        return attrs


class MessageSerializer(ExternalIdMixin, serializers.ModelSerializer):
    phone = serializers.CharField(required=False, max_length=30, help_text="Telefone com DDD. Opcional se `client` for enviado.")
    client_company = serializers.CharField(source="client.company", read_only=True, default=None, allow_null=True)

    class Meta:
        model = Message
        fields = ["id", "phone", "client", "client_company", "text", "status", "error", "external_id", "origin", "created_at"]
        read_only_fields = ["status", "error", "origin"]
        extra_kwargs = {
            "client": {"help_text": "Id do cliente. Sem `phone`, usa o telefone do cadastro."},
            "text": {"help_text": "Texto da mensagem, até 4096 caracteres."},
        }

    def validate(self, attrs):
        phone = attrs.get("phone") or (attrs["client"].phone if attrs.get("client") else "")
        if not phone:
            raise serializers.ValidationError({"phone": "Informe `phone` ou `client`."})
        try:
            attrs["phone"] = normalize_phone(phone)
        except EvolutionError as error:
            raise serializers.ValidationError({"phone": str(error)}) from None
        return attrs


class ApiKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = ApiKey
        fields = ["id", "name", "prefix", "created_at", "last_used_at"]
        read_only_fields = ["prefix", "last_used_at"]


class PaySerializer(serializers.Serializer):
    paid_on = serializers.DateField(required=False, help_text="Data do pagamento. Padrão: hoje.")


class MonthSerializer(serializers.Serializer):
    month = serializers.RegexField(r"^\d{4}-(0[1-9]|1[0-2])$", required=False, help_text="Mês no formato AAAA-MM. Padrão: mês atual.")


class CategoryTotalSerializer(serializers.Serializer):
    category = serializers.CharField()
    total = serializers.DecimalField(max_digits=14, decimal_places=2)


class HistorySerializer(serializers.Serializer):
    month = serializers.CharField()
    income = serializers.DecimalField(max_digits=14, decimal_places=2)
    expense = serializers.DecimalField(max_digits=14, decimal_places=2)


class SummarySerializer(serializers.Serializer):
    month = serializers.CharField()
    received = serializers.DecimalField(max_digits=14, decimal_places=2, help_text="Receitas e mensalidades recebidas no mês.")
    to_receive = serializers.DecimalField(max_digits=14, decimal_places=2)
    paid = serializers.DecimalField(max_digits=14, decimal_places=2)
    to_pay = serializers.DecimalField(max_digits=14, decimal_places=2)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2, help_text="Recebido menos pago.")
    expected_balance = serializers.DecimalField(max_digits=14, decimal_places=2, help_text="Saldo do mês se tudo que está pendente se confirmar.")
    active_clients = serializers.IntegerField()
    monthly_contracts = serializers.DecimalField(max_digits=14, decimal_places=2)
    expenses_by_category = CategoryTotalSerializer(many=True)
    history = HistorySerializer(many=True)


class ReminderSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=["conta_a_pagar", "conta_a_receber", "cobranca", "compromisso"])
    id = serializers.IntegerField()
    title = serializers.CharField()
    date = serializers.DateField()
    time = serializers.TimeField(allow_null=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    days_left = serializers.IntegerField(help_text="Dias até a data. Negativo = atrasado.")
    overdue = serializers.BooleanField()
    detail = serializers.CharField(allow_blank=True)


class CategoriesSerializer(serializers.Serializer):
    receita = serializers.ListField(child=serializers.CharField())
    despesa = serializers.ListField(child=serializers.CharField())
