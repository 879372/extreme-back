from datetime import date

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from clients.evolution import EvolutionError, EvolutionTimeout, send_text

from . import services
from .auth import PanelOnly
from .models import ApiKey, Appointment, Entry, Message, Origin
from .serializers import (
    DEFAULT_CATEGORIES, ApiKeySerializer, AppointmentSerializer, CategoriesSerializer, EntrySerializer,
    MessageSerializer, MonthSerializer, PaySerializer, ReminderSerializer, SummarySerializer,
)

MONTH = OpenApiParameter("month", str, description="Mês no formato AAAA-MM.")


def read_month(data):
    """Devolve (ano, mês); padrão é o mês atual."""
    form = MonthSerializer(data=data)
    form.is_valid(raise_exception=True)
    value = form.validated_data.get("month")
    if not value:
        today = timezone.localdate()
        return today.year, today.month
    year, month = map(int, value.split("-"))
    if not 2000 <= year <= 2100:
        raise serializers.ValidationError({"month": "Ano fora do intervalo."})
    return year, month


class IdempotentCreateMixin:
    """Mesmo external_id devolve o registro existente (200) em vez de duplicar."""

    def create(self, request, *args, **kwargs):
        external_id = request.data.get("external_id") if hasattr(request.data, "get") else None
        if external_id:
            existing = self.get_serializer_class().Meta.model.objects.filter(external_id=str(external_id)).first()
            if existing:
                return Response(self.get_serializer(existing).data, status=status.HTTP_200_OK)
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(origin=Origin.API if isinstance(self.request.auth, ApiKey) else Origin.PANEL)


@extend_schema_view(
    list=extend_schema(
        summary="Listar receitas, despesas e contas",
        description="Sem filtros, devolve tudo. Com `month`, traz o que foi pago no mês e o que vence nele.",
        parameters=[
            MONTH,
            OpenApiParameter("kind", str, enum=["receita", "despesa"]),
            OpenApiParameter("status", str, enum=["pendente", "pago"]),
            OpenApiParameter("overdue", bool, description="`true` traz só as contas vencidas."),
            OpenApiParameter("search", str, description="Busca na descrição e na categoria."),
        ],
    ),
    create=extend_schema(
        summary="Cadastrar receita, despesa ou conta",
        description=(
            "Gasto já feito: `kind=despesa`, `status=pago`. Conta a pagar: `kind=despesa`, `status=pendente`.\n\n"
            "Não cadastre aqui a mensalidade de um cliente: use as cobranças (`/api/charges/`), que já entram como receita."
        ),
    ),
    retrieve=extend_schema(summary="Ver um lançamento"),
    update=extend_schema(summary="Substituir um lançamento"),
    partial_update=extend_schema(summary="Editar campos de um lançamento"),
)
@extend_schema(tags=["Financeiro"])
class EntryViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    queryset = Entry.objects.all()
    serializer_class = EntrySerializer

    def get_queryset(self):
        queryset, params = super().get_queryset(), self.request.query_params
        if self.action != "list":
            return queryset
        if params.get("month"):
            start, end = services.month_bounds(*read_month({"month": params["month"]}))
            queryset = queryset.filter(Q(status="pago", paid_on__gte=start, paid_on__lt=end) | Q(status="pendente", due_date__gte=start, due_date__lt=end))
        if params.get("kind"):
            queryset = queryset.filter(kind=params["kind"])
        if params.get("status"):
            queryset = queryset.filter(status=params["status"])
        if params.get("overdue", "").lower() == "true":
            queryset = queryset.filter(status="pendente", due_date__lt=timezone.localdate())
        if params.get("search"):
            queryset = queryset.filter(Q(description__icontains=params["search"]) | Q(category__icontains=params["search"]))
        return queryset

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        if serializer.instance.status == Entry.Status.PAID:
            serializer.instance.create_next()

    @transaction.atomic
    def perform_update(self, serializer):
        was_paid = serializer.instance.status == Entry.Status.PAID
        entry = serializer.save()
        if entry.status == Entry.Status.PAID and not was_paid:
            entry.create_next()

    @extend_schema(summary="Marcar como pago ou recebido", request=PaySerializer, responses=EntrySerializer)
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def pay(self, request, pk=None):
        form = PaySerializer(data=request.data)
        form.is_valid(raise_exception=True)
        entry = self.get_object()
        if entry.status != Entry.Status.PAID:
            entry.status = Entry.Status.PAID
            entry.paid_on = form.validated_data.get("paid_on") or timezone.localdate()
            entry.save()
            entry.create_next()
        return Response(self.get_serializer(entry).data)


@extend_schema_view(
    list=extend_schema(
        summary="Listar compromissos",
        parameters=[
            OpenApiParameter("from", date, description="A partir desta data (AAAA-MM-DD)."),
            OpenApiParameter("to", date, description="Até esta data, inclusive."),
            OpenApiParameter("done", bool),
        ],
    ),
    create=extend_schema(summary="Cadastrar compromisso"),
    retrieve=extend_schema(summary="Ver um compromisso"),
    update=extend_schema(summary="Substituir um compromisso"),
    partial_update=extend_schema(summary="Editar ou concluir um compromisso", description="Para concluir, envie `{\"done\": true}`."),
)
@extend_schema(tags=["Agenda"])
class AppointmentViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    queryset = Appointment.objects.select_related("client").all()
    serializer_class = AppointmentSerializer

    def get_queryset(self):
        queryset, params = super().get_queryset(), self.request.query_params
        if self.action != "list":
            return queryset
        for name, lookup in (("from", "starts_at__gte"), ("to", "starts_at__lt")):
            if params.get(name):
                try:
                    day = date.fromisoformat(params[name])
                except ValueError:
                    raise serializers.ValidationError({name: "Use o formato AAAA-MM-DD."}) from None
                queryset = queryset.filter(**{lookup: services.local_start(day if name == "from" else day + services.timedelta(days=1))})
        if params.get("done"):
            queryset = queryset.filter(done=params["done"].lower() == "true")
        return queryset


@extend_schema_view(
    list=extend_schema(summary="Listar mensagens enviadas", description="As 100 mais recentes."),
    retrieve=extend_schema(summary="Ver uma mensagem"),
    create=extend_schema(
        summary="Enviar mensagem de WhatsApp",
        description=(
            "Envia na hora, pelo WhatsApp do Kaio. Informe `phone` ou `client`, e sempre um `external_id` único.\n\n"
            "- **201**: enviada.\n"
            "- **200**: esse `external_id` já foi usado; nada foi reenviado. Veja `status`.\n"
            "- **502**: não saiu. Com `status=falhou`, repita a chamada com o mesmo `external_id`. "
            "Com `status=sem_confirmacao`, ela pode ter chegado: não reenvie sem confirmar com o Kaio.\n"
            "- **429**: limite de 20 por minuto."
        ),
        responses={201: MessageSerializer, 200: MessageSerializer, 502: MessageSerializer},
    ),
)
@extend_schema(tags=["WhatsApp"])
class MessageViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = Message.objects.select_related("client").all()
    serializer_class = MessageSerializer
    throttle_scope = "messages"

    def get_throttles(self):
        return [ScopedRateThrottle()] if self.action == "create" else []

    def list(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_queryset()[:100], many=True).data)

    def create(self, request, *args, **kwargs):
        form = self.get_serializer(data=request.data)
        form.is_valid(raise_exception=True)
        external_id = form.validated_data.get("external_id")
        try:
            # O registro vem antes do envio: chamadas repetidas ou simultâneas param aqui.
            with transaction.atomic():
                message = form.save(origin=Origin.API if isinstance(request.auth, ApiKey) else Origin.PANEL)
        except IntegrityError:
            message = Message.objects.get(external_id=external_id)
            # Só uma falha certa pode ser tentada de novo, e por uma chamada de cada vez.
            retry = Message.objects.filter(pk=message.pk, status=Message.Status.FAILED).update(status=Message.Status.SENDING, error="")
            message.refresh_from_db()
            if not retry:
                return Response(self.get_serializer(message).data)
        try:
            send_text(message.phone, message.text)
            message.status = Message.Status.SENT
        except EvolutionTimeout as error:
            message.status, message.error = Message.Status.UNKNOWN, str(error)
        except EvolutionError as error:
            message.status, message.error = Message.Status.FAILED, str(error)
        message.save(update_fields=["status", "error"])
        code = status.HTTP_201_CREATED if message.status == Message.Status.SENT else status.HTTP_502_BAD_GATEWAY
        return Response(self.get_serializer(message).data, status=code)


class SummaryView(APIView):
    @extend_schema(tags=["Financeiro"], summary="Resumo do mês", parameters=[MONTH], responses=SummarySerializer)
    def get(self, request):
        return Response(SummarySerializer(services.month_summary(*read_month(request.query_params))).data)


class RemindersView(APIView):
    @extend_schema(
        tags=["Agenda"],
        summary="Lembretes: contas, cobranças e compromissos",
        description="Use para avisar o Kaio. Sem `days`, respeita a antecedência escolhida em cada item e inclui contas atrasadas.",
        parameters=[OpenApiParameter("days", int, description="Traz tudo dos próximos N dias (0 a 60).")],
        responses=ReminderSerializer(many=True),
    )
    def get(self, request):
        days = request.query_params.get("days")
        if days is not None:
            if not days.isdecimal() or int(days) > 60:
                raise serializers.ValidationError({"days": "Use um número de 0 a 60."})
            days = int(days)
        return Response(ReminderSerializer(services.reminders(days), many=True).data)


class CategoriesView(APIView):
    @extend_schema(tags=["Financeiro"], summary="Listar categorias", responses=CategoriesSerializer)
    def get(self, request):
        result = {}
        for kind, names in DEFAULT_CATEGORIES.items():
            used = Entry.objects.filter(kind=kind).exclude(category="").order_by("category").values_list("category", flat=True).distinct()
            result[kind] = names + [name for name in used if name not in names]
        return Response(result)


class ApiKeyViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Tokens de integração. Excluir revoga na hora."""

    queryset = ApiKey.objects.all()
    serializer_class = ApiKeySerializer
    permission_classes = [PanelOnly]

    def get_queryset(self):
        return super().get_queryset().filter(user=self.request.user)

    def create(self, request, *args, **kwargs):
        form = self.get_serializer(data=request.data)
        form.is_valid(raise_exception=True)
        key, raw = ApiKey.issue(request.user, form.validated_data["name"])
        return Response({**self.get_serializer(key).data, "token": raw}, status=status.HTTP_201_CREATED)
