# Instalação da nuvem

## Requisitos

- Servidor Linux com Docker 24+ e Docker Compose v2. 2 vCPU e 4 GB de RAM atendem farms de até ~50 máquinas.
- Um domínio (ex.: `farm.suaempresa.com.br`) apontando para o IP do servidor, com as portas 80 e 443 abertas.
- Qualquer provedor serve: AWS, GCP, Azure, DigitalOcean, Hetzner, Oracle Cloud ou um servidor próprio. Nada no projeto depende de um provedor específico.

## Passo a passo

```bash
git clone <repositório> && cd <repositório>/printfarm
cp .env.example .env
```

Edite o `.env`. Os campos obrigatórios são:

| Variável | Como gerar |
|---|---|
| `DOMAIN` | seu domínio |
| `POSTGRES_PASSWORD` | `openssl rand -hex 24` |
| `SECRET_KEY` | `openssl rand -hex 32` |
| `ENCRYPTION_KEY` | `openssl rand -base64 32` (**guarde uma cópia segura**: sem ela, as credenciais das impressoras não podem ser decifradas) |

```bash
docker compose up -d --build
docker compose ps            # todos "healthy"
curl https://SEU_DOMINIO/api/health
```

Abra `https://SEU_DOMINIO/setup` e crie a organização e o administrador. A tela `/setup` funciona uma única vez. Como alternativa, preencha `BOOTSTRAP_ADMIN_*` no `.env`.

Em produção, a API **se recusa a iniciar** se `SECRET_KEY` for fraca, se `ENCRYPTION_KEY` faltar ou se `PUBLIC_URL` não usar HTTPS.

### Armazenamento S3 (opcional)

```
STORAGE_BACKEND=s3
S3_BUCKET=m2m-farm
S3_ENDPOINT_URL=        # vazio para AWS; URL do provedor para R2/B2/Spaces/MinIO
S3_REGION=sa-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

Para usar o MinIO local: `docker compose --profile s3 up -d`, `S3_ENDPOINT_URL=http://minio:9000`, `S3_SERVER_SIDE_ENCRYPTION=` (vazio). Crie o bucket pelo console do MinIO na porta 9001, exposta só dentro da rede Docker. Use `docker compose port` ou um túnel SSH para acessá-lo.

## Atualizar a versão

```bash
git pull
deploy/backup.sh /srv/backups        # sempre antes de atualizar
docker compose up -d --build         # a API aplica as migrações (alembic upgrade head) ao iniciar
```

## Monitoramento

- **Saúde:** `GET /api/health` responde `database`, `redis` e `gateways_connected`. Aponte um monitor externo para essa URL (UptimeRobot, Better Stack, Grafana Synthetic, etc.).
- **Health checks do Docker:** `api` e `web` têm `HEALTHCHECK`, e `docker compose ps` mostra o estado.
- **Logs:** em JSON no stdout (Caddy) e texto estruturado (API), com rotação de 5 × 20 MB por serviço. Ver com `docker compose logs -f api`. Para centralizar, use o driver de log do Docker (Loki, CloudWatch, etc.).
- **Dentro do sistema:** a aba Gateways mostra temperatura e carga da CPU, memória e disco livres, mensagens na fila offline e o último contato de cada gateway. A auditoria fica em Configurações → Auditoria.

## Desenvolvimento local

```bash
# Banco e Redis
docker run -d --name m2m-pg -e POSTGRES_USER=m2m -e POSTGRES_PASSWORD=m2m -e POSTGRES_DB=m2m -p 5432:5432 postgres:16-alpine
docker run -d --name m2m-redis -p 6379:6379 redis:7-alpine

# API
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt && pip install -e ../gateway
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# Interface (outro terminal). /api é reescrito para a API; defina NEXT_PUBLIC_WS_URL=ws://localhost:8000 para o tempo real
cd frontend && npm install && NEXT_PUBLIC_WS_URL=ws://localhost:8000 npm run dev
```

## CI

`.github/workflows/printfarm.yml` roda em todo push que altera `printfarm/`. Ele executa lint, migrações (upgrade, check, downgrade, upgrade), testes da API em PostgreSQL, testes do gateway, checagem de tipos e build da interface, e build das três imagens Docker. A publicação das imagens num registro e o deploy automático dependem do provedor escolhido. Acrescente um job `docker push` + `ssh deploy` com os segredos do seu ambiente.
