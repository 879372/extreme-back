# Kaibez — Backend

API em Django + Django REST Framework: clientes, cobranças, financeiro (receitas, despesas e contas), agenda e lembretes.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

A API REST de clientes fica em `http://localhost:8000/api/clients/`, o login do painel em `http://localhost:8000/api/auth/login/` e o Django Admin em `http://localhost:8000/admin/`.

Use no site as mesmas credenciais criadas com `createsuperuser`.

## Produção

- API: `https://extreme-api-production-b938.up.railway.app`
- Health check: `https://extreme-api-production-b938.up.railway.app/health/`
- Banco: PostgreSQL privado no Railway

O deploy executa automaticamente as migrações e a coleta de arquivos estáticos antes de iniciar o Gunicorn. No frontend da Vercel, configure:

```env
NEXT_PUBLIC_API_URL=https://extreme-api-production-b938.up.railway.app
```

## Integração com o Muse

1. No painel, abra **Ajustes** e crie um token. Ele começa com `kbz_` e só aparece uma vez.
2. Envie ao Muse o token e o Swagger: `https://<api>/api/schema/` (ou o arquivo `openapi.yaml`, gerado com `python manage.py spectacular --file openapi.yaml`).
3. O Muse manda `Authorization: Bearer kbz_...`. O token consulta, cadastra, edita e envia WhatsApp; não exclui nem mexe em tokens e na chave PIX.

A documentação navegável fica em `/api/docs/`.

## WhatsApp

`POST /api/messages/` envia uma mensagem na hora pela Evolution API. Configure `EVOLUTION_API_URL`, `EVOLUTION_API_KEY` e `EVOLUTION_INSTANCE` (padrão: `kaio`). Na Evolution Go, use `EVOLUTION_GO_URL` e `EVOLUTION_GO_API_KEY`.

Toda mensagem fica registrada e aparece em **Ajustes** no painel. O limite é de 20 por minuto.
