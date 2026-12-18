"""Cálculos do financeiro e montagem dos lembretes."""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from clients.models import Charge, Client

from .models import Appointment, Entry

ZERO = Decimal("0.00")


def month_bounds(year, month):
    start = date(year, month, 1)
    return start, shift_month(start, 1)


def shift_month(start, delta):
    index = start.year * 12 + start.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


def local_start(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def _rows(start, end):
    """Lançamentos e mensalidades: pagos contam no dia do pagamento; pendentes, no vencimento."""
    entries = Entry.objects.filter(
        Q(status=Entry.Status.PAID, paid_on__gte=start, paid_on__lt=end)
        | Q(status=Entry.Status.PENDING, due_date__gte=start, due_date__lt=end)
    )
    for e in entries:
        paid = e.status == Entry.Status.PAID
        yield e.kind, paid, e.amount, e.category or "Sem categoria", e.paid_on if paid else e.due_date
    charges = Charge.objects.filter(
        Q(status=Charge.Status.PAID, paid_at__gte=local_start(start), paid_at__lt=local_start(end))
        | Q(status=Charge.Status.PENDING, due_date__gte=start, due_date__lt=end)
    )
    for c in charges:
        paid = c.status == Charge.Status.PAID
        yield Entry.Kind.INCOME, paid, c.amount, "Mensalidades", timezone.localdate(c.paid_at) if paid else c.due_date


def month_summary(year, month):
    start, end = month_bounds(year, month)
    first = shift_month(start, -5)
    history = {shift_month(first, i): {"income": ZERO, "expense": ZERO} for i in range(6)}
    totals = {("receita", True): ZERO, ("receita", False): ZERO, ("despesa", True): ZERO, ("despesa", False): ZERO}
    categories = defaultdict(lambda: ZERO)
    for kind, paid, amount, category, day in _rows(first, end):
        if paid:
            history[day.replace(day=1)]["income" if kind == "receita" else "expense"] += amount
        if day >= start:
            totals[(kind, paid)] += amount
            if kind == "despesa":
                categories[category] += amount
    received, to_receive = totals[("receita", True)], totals[("receita", False)]
    paid, to_pay = totals[("despesa", True)], totals[("despesa", False)]
    active = Client.objects.filter(status=Client.Status.ACTIVE)
    return {
        "month": start.strftime("%Y-%m"),
        "received": received,
        "to_receive": to_receive,
        "paid": paid,
        "to_pay": to_pay,
        "balance": received - paid,
        "expected_balance": received + to_receive - paid - to_pay,
        "active_clients": active.count(),
        "monthly_contracts": sum((c.monthly_value for c in active), ZERO),
        "expenses_by_category": [
            {"category": name, "total": total} for name, total in sorted(categories.items(), key=lambda i: -i[1])
        ],
        "history": [{"month": m.strftime("%Y-%m"), **v} for m, v in history.items()],
    }


def reminders(days=None, now=None):
    """Tudo que pede atenção. Sem `days`, respeita a antecedência de cada item."""
    now = now or timezone.now()
    today = timezone.localdate(now)
    items = []
    for e in Entry.objects.filter(status=Entry.Status.PENDING, due_date__lte=today + timedelta(days=60 if days is None else days)):
        left = (e.due_date - today).days
        if days is None and left > e.remind_days_before:
            continue
        items.append({
            "type": "conta_a_pagar" if e.kind == Entry.Kind.EXPENSE else "conta_a_receber", "id": e.id,
            "title": e.description, "date": e.due_date, "time": None, "amount": e.amount, "days_left": left, "overdue": left < 0,
            "detail": e.category,
        })
    for c in Charge.objects.select_related("client").filter(status=Charge.Status.PENDING, due_date__lte=today + timedelta(days=3 if days is None else days)):
        left = (c.due_date - today).days
        items.append({
            "type": "cobranca", "id": c.id, "title": c.client.company, "date": c.due_date, "time": None, "amount": c.amount,
            "days_left": left, "overdue": left < 0, "detail": "Mensalidade de cliente",
        })
    limit = now + timedelta(days=30) if days is None else local_start(today + timedelta(days=days + 1))
    for a in Appointment.objects.filter(done=False, starts_at__gte=local_start(today), starts_at__lte=limit):
        start = timezone.localtime(a.starts_at)
        left = (start.date() - today).days
        if days is None and left > 0 and a.starts_at - timedelta(minutes=a.remind_minutes_before) > now:
            continue
        items.append({
            "type": "compromisso", "id": a.id, "title": a.title, "date": start.date(), "time": start.time(), "amount": None,
            "days_left": left, "overdue": a.starts_at < now, "detail": a.location,
        })
    return sorted(items, key=lambda i: (i["date"], i["time"] or time.min))


def generate_charges(year, month):
    """Cria as mensalidades do mês para clientes ativos. Repetir a chamada não duplica."""
    start, end = month_bounds(year, month)
    last_day = (end - timedelta(days=1)).day
    created = []
    clients = Client.objects.filter(status=Client.Status.ACTIVE, billing_day__isnull=False, monthly_value__gt=0)
    for client in clients:
        # Se já existe cobrança no mês (mesmo em outro dia), não cria outra.
        if client.charges.filter(due_date__gte=start, due_date__lt=end).exists():
            continue
        created.append(Charge.objects.create(client=client, due_date=start.replace(day=min(client.billing_day, last_day)), amount=client.monthly_value))
    return created
