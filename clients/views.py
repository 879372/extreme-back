from django.db.models import Q
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from finance.auth import PanelOnly
from finance.serializers import MonthSerializer
from finance.services import generate_charges, local_start, month_bounds
from finance.views import read_month

from .models import BillingSettings, Charge, Client
from .serializers import BillingSettingsSerializer, ChargeSerializer, ClientSerializer


@extend_schema_view(
    list=extend_schema(summary="Listar clientes"),
    create=extend_schema(summary="Cadastrar cliente"),
    retrieve=extend_schema(summary="Ver um cliente"),
    update=extend_schema(summary="Substituir um cliente"),
    partial_update=extend_schema(summary="Editar campos de um cliente"),
)
@extend_schema(tags=["Clientes"])
class ClientViewSet(viewsets.ModelViewSet):
    queryset = Client.objects.all()
    serializer_class = ClientSerializer


class BillingSettingsViewSet(viewsets.ModelViewSet):
    queryset = BillingSettings.objects.all()
    serializer_class = BillingSettingsSerializer
    permission_classes = [PanelOnly]


@extend_schema_view(
    list=extend_schema(
        summary="Listar cobranças de clientes",
        parameters=[
            OpenApiParameter("client", int, description="Id do cliente."),
            OpenApiParameter("status", str, enum=["Pendente", "Pago"]),
            OpenApiParameter("month", str, description="AAAA-MM. Pagas no mês ou que vencem nele."),
        ],
    ),
    create=extend_schema(summary="Cadastrar cobrança", description="Só pode haver uma cobrança por cliente em cada data de vencimento."),
    retrieve=extend_schema(summary="Ver uma cobrança"),
    update=extend_schema(summary="Substituir uma cobrança"),
    partial_update=extend_schema(summary="Editar ou dar baixa", description="Para dar baixa, envie `{\"status\": \"Pago\"}`."),
)
@extend_schema(tags=["Cobranças"])
class ChargeViewSet(viewsets.ModelViewSet):
    queryset = Charge.objects.select_related("client").all()
    serializer_class = ChargeSerializer

    def get_queryset(self):
        queryset, params = super().get_queryset(), self.request.query_params
        if self.action != "list":
            return queryset
        if params.get("client", "").isdecimal():
            queryset = queryset.filter(client_id=params["client"])
        if params.get("status"):
            queryset = queryset.filter(status=params["status"])
        if params.get("month"):
            start, end = month_bounds(*read_month({"month": params["month"]}))
            queryset = queryset.filter(
                Q(status="Pago", paid_at__gte=local_start(start), paid_at__lt=local_start(end))
                | Q(status="Pendente", due_date__gte=start, due_date__lt=end)
            )
        return queryset

    @extend_schema(
        summary="Gerar as mensalidades do mês",
        description="Cria uma cobrança para cada cliente ativo com dia de cobrança. Pode repetir sem duplicar.",
        request=MonthSerializer,
        responses={201: ChargeSerializer(many=True)},
    )
    @action(detail=False, methods=["post"])
    def generate(self, request):
        created = generate_charges(*read_month(request.data))
        return Response(self.get_serializer(created, many=True).data, status=status.HTTP_201_CREATED)
