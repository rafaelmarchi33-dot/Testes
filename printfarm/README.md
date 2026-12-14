# MIND2MATTER 3D PRINT FARM OS

Plataforma cloud para gerenciar uma farm de impressão 3D: frota, fila, produção, pedidos, filamentos, financeiro, manutenção, câmeras, relatórios e assistente de IA. Inclui o **M2M Edge Gateway**, o agente local que conversa com as impressoras.

- **Nuvem:** API FastAPI (REST + WebSocket), PostgreSQL, Redis e interface Next.js em PWA (iPhone, iPad, desktop). Idioma pt-BR, valores em BRL, fuso America/Sao_Paulo.
- **Gateway:** Raspberry Pi 5 ou mini PC Linux. Abre só conexões de saída para a nuvem e conversa com as impressoras pela rede local.
- **Princípio do sistema:** nada é simulado. Uma impressora só aparece online depois de responder ao gateway. Um comando só é liberado depois de uma validação real. Valores calculados levam a etiqueta "Estimado".

```
printfarm/
├── backend/     API FastAPI, modelos, migrações Alembic, serviços, testes
├── gateway/     M2M Edge Gateway (agente Python, adaptadores, systemd, instalador)
├── frontend/    Interface Next.js + Tailwind (PWA)
├── deploy/      Caddyfile, backup.sh, restore.sh
├── docs/        Documentação (ver índice abaixo)
├── docker-compose.yml
└── .env.example
```

## Início rápido (produção)

```bash
cp .env.example .env        # preencha DOMAIN, POSTGRES_PASSWORD, SECRET_KEY, ENCRYPTION_KEY
docker compose up -d --build
# abra https://SEU_DOMINIO/setup e crie o administrador
```

Depois, no Raspberry Pi da farm: `sudo ./gateway/deploy/install.sh --cloud https://SEU_DOMINIO --code CODIGO`. O passo a passo completo está em [docs/gateway.md](docs/gateway.md).

## Documentação

| Documento | Conteúdo |
|---|---|
| [docs/arquitetura.md](docs/arquitetura.md) | Componentes, protocolo gateway↔nuvem, decisões técnicas |
| [docs/instalacao.md](docs/instalacao.md) | Nuvem com Docker Compose, ambiente de desenvolvimento, monitoramento |
| [docs/gateway.md](docs/gateway.md) | Instalação do gateway em Raspberry Pi 5 / mini PC, atualização assinada |
| [docs/bambu-a1-combo.md](docs/bambu-a1-combo.md) | Como conectar a Bambu Lab A1 Combo (LAN Only, Developer Mode, validação) |
| [docs/seguranca.md](docs/seguranca.md) | Autenticação, RBAC, criptografia, auditoria, modelo de ameaças |
| [docs/backup.md](docs/backup.md) | Backup, restauração e teste de recuperação |
| [docs/manual-administrador.md](docs/manual-administrador.md) | Manual do administrador: impressoras, gateway, câmeras, filamentos, acompanhamento |

## Testes

```bash
cd backend && pip install -r requirements-dev.txt && pip install -e ../gateway
pytest -q                                   # SQLite temporário
TEST_DATABASE_URL=postgresql+psycopg://m2m:m2m@localhost:5432/m2m_test pytest -q   # PostgreSQL
cd ../gateway && pytest -q tests
cd ../frontend && npm ci && npx tsc --noEmit && npm run build
```

A suíte inclui um teste de ponta a ponta. Ele sobe a API real e o agente real do gateway e usa o adaptador Moonraker contra uma **bancada de teste**: um servidor local que implementa a API Moonraker. A bancada é um dublê de teste, não uma impressora, e só existe dentro dos testes. O teste cobre pareamento, status online confirmado, bloqueio de comandos até a validação, pausa idempotente, histórico e a detecção de queda de conexão.

## Situação das funcionalidades

### Implementado e testado

- **Contas e acesso:** login com Argon2 e bloqueio após 5 tentativas; JWT com refresh token rotativo; perfis Administrador, Operador, Financeiro e Consulta, com permissões extras por usuário; isolamento entre organizações; auditoria de ações críticas.
- **Gateways:** cadastro com código de pareamento de uso único; token guardado só como hash; revogação; conexão apenas de saída via WebSocket; fila persistente no gateway com reenvio na ordem e sem duplicar (seq + ack); métricas do host; logs remotos; descoberta de impressoras (SSDP da Bambu e varredura HTTP de Moonraker e OctoPrint).
- **Adaptadores:**
  - **Bambu Lab LAN:** MQTT TLS 8883, FTPS 990, câmera JPEG 6000 ou RTSPS 322, fixação do certificado (TOFU), AMS.
  - **Klipper/Moonraker.**
  - **OctoPrint.**
  - Cada adaptador declara só as capacidades que realmente tem.
- **Frota:** status vindo só do gateway; offline com motivo; telemetria (bicos, mesa, câmara, progresso, camada, AMS); histórico com gráfico; eventos; histórico de execuções; contadores de horas e ciclos; modo manutenção.
- **Comandos (pausar, retomar, cancelar, iniciar, luz):**
  - Exigem a capacidade suportada, uma validação real da conexão e a confirmação dos pré-requisitos pelo administrador.
  - Cancelar e iniciar pedem confirmação explícita.
  - São idempotentes e auditados.
- **Arquivos:** upload de G-code e 3MF com leitura de metadados (tempo, filamento, material); envio ao gateway por URL assinada com SHA-256 conferido.
- **Fila inteligente:** prioridade, compatibilidade de formato, material, cor e bico, bloqueio de máquinas offline ou em manutenção, distribuição sugerida e aprovação manual.
- **Produção e pedidos:** produtos, pedidos com status e histórico, lotes, unidades, consumo de filamento por execução, baixa automática do carretel.
- **Materiais:** materiais, carretéis, estoque mínimo, alertas de estoque baixo, consumo por período.
- **Financeiro:** custo por execução (material, energia, depreciação, mão de obra, falhas), despesas, margem por produto, simulador de preço. Tudo marcado como "Estimado".
- **Manutenção:** planos por horas, ciclos ou dias; registros; alertas de vencimento.
- **Alertas e IA:**
  - Detecção de interrupção (perda de conexão, erro da impressora, anomalias de temperatura e progresso).
  - Notificações dentro do app e por Telegram, e-mail, WhatsApp ou webhook.
  - Assistente M2M AI Factory: ferramentas consultam dados reais, e ações propostas só rodam com aprovação humana.
  - Visão computacional: alerta só depois de 2 quadros com confiança ≥ 0,75 e nunca pausa sozinha.
- **Automação:** regras de gatilho e ação (concluída → notificar, máquina livre → verificar fila, estoque baixo, manutenção, etc.).
- **Relatórios e dashboard:** dashboard executivo com filtros; relatórios em CSV, XLSX, PDF e JSON; busca global.
- **Interface:** PWA responsiva com 15 áreas no menu, atualização em tempo real por WebSocket, gráficos com alternativa em tabela.
- **Infraestrutura:** Docker Compose, HTTPS automático com Caddy, migrações Alembic, backup e restauração testados, CI no GitHub Actions, armazenamento local ou S3 (testado com S3 em memória).

### Pendente / próximos passos

- Importação real de pedidos do Mercado Livre e Shopee. A estrutura de integração está pronta, mas falta o app OAuth.
- Notificações push no navegador (Web Push com chaves VAPID). Hoje as notificações chegam no app, por WebSocket, e pelos canais externos.
- Fatiamento na nuvem: o sistema recebe arquivos já fatiados e não fatia STL.
- Escala horizontal da API (mais de 1 processo): exige mover o hub de gateways para Redis pub/sub com afinidade de sessão. A arquitetura está descrita em docs/arquitetura.md.
- Modelo próprio de detecção de falhas treinado com imagens da farm. Hoje a análise visual usa o Claude e depende da chave da API.
- Adaptadores dedicados para Creality (firmware não Klipper), Anycubic e Elegoo. Os modelos dessas marcas que rodam Klipper/Moonraker ou OctoPrint já funcionam por esses adaptadores.

### Depende de hardware ou credenciais

| Item | O que falta | Como validar |
|---|---|---|
| Bambu Lab A1 Combo real | Impressora em LAN Only + Developer Mode, Access Code e número de série | Página da impressora → **Validar conexão** (docs/bambu-a1-combo.md) |
| Início de impressão na Bambu | Confirmar o esquema de URL aceito pelo firmware (`ftp:///` ou `file:///sdcard/`) | Enviar um arquivo pequeno e conferir; ajustar `start_url_scheme` |
| Câmera da A1 (porta 6000) | Hardware real | Aba **Câmera** da impressora → Capturar |
| Assistente de IA e visão | `ANTHROPIC_API_KEY` | Sem a chave, o assistente responde em "modo local" e a visão fica desativada |
| Telegram / e-mail / WhatsApp | Token do bot, servidor SMTP, conta Meta Business | Integrações → Testar |
| Armazenamento S3 | Bucket e credenciais | `STORAGE_BACKEND=s3` |
| Mercado Livre | App no DevCenter (client_id e secret) | Integrações |
| Atualização remota do gateway | Par de chaves Ed25519 (a pública no gateway, a privada para assinar) | docs/gateway.md |
| HTTPS público | Domínio apontando para o servidor | Caddy emite o certificado sozinho |
