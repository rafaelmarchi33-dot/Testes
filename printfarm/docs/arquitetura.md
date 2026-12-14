# Arquitetura

```
 Navegador / PWA (iPhone, iPad, desktop)
        │  HTTPS + WSS (/ws/ui)
        ▼
 ┌──────────────── Nuvem ────────────────┐
 │ Caddy (TLS)                           │
 │  ├─ /api/*, /ws/*  → API FastAPI      │──── PostgreSQL (dados)
 │  └─ resto          → Next.js (web)    │──── Redis (rate limit, fan-out de eventos)
 │                                       │──── Armazenamento local ou S3 (arquivos, imagens)
 │                                       │──── Claude API (opcional: assistente e visão)
 └───────────────────▲───────────────────┘
                     │ WSS de SAÍDA (/ws/gateway), token Bearer
 ┌───────────────────┴───── Rede da farm ┐
 │ M2M Edge Gateway (Raspberry Pi 5 / mini PC)
 │  ├─ Bambu LAN: MQTT TLS 8883, FTPS 990, câmera 6000/322
 │  ├─ Moonraker (Klipper): HTTP 7125
 │  └─ OctoPrint: HTTP + API key
 └───────────────────────────────────────┘
```

## Por que um gateway

As impressoras ficam na rede local, atrás de NAT, e falam protocolos locais. A nuvem nunca acessa as impressoras diretamente e nunca finge acessar. O gateway:

1. abre **só conexões de saída** para a nuvem, então não é preciso abrir portas no roteador;
2. conversa com cada impressora pelos métodos oficiais ou documentados dela;
3. guarda telemetria e eventos numa fila SQLite enquanto a internet está fora e reenvia tudo, na ordem, quando ela volta;
4. executa só os comandos que a nuvem autorizou, e somente para capacidades que o adaptador declarou.

O status "online" de uma impressora existe só quando o gateway recebeu dados dela há menos de `PRINTER_OFFLINE_SECONDS`. Quando o gateway cai, todas as impressoras dele ficam offline, com o motivo "gateway desconectado".

## Protocolo gateway ↔ nuvem

WebSocket JSON em `/ws/gateway`, com `Authorization: Bearer <token>`. O token é emitido no pareamento, guardado na nuvem só como SHA-256 e revogável.

| Sentido | Mensagens |
|---|---|
| gateway → nuvem | `hello` (versão, host, IP, último seq), `metrics`, `telemetry`*, `capabilities`*, `event`*, `log`, `snapshot`, `ping` |
| nuvem → gateway | `config` (impressoras e câmeras), `command`, `validate`, `discover`, `snapshot`, `update`, `ack` |
| respostas | `response`, `command_result`, `validation_result`, `discovery_result`, `snapshot_result`, `update_result`, associadas por `request_id` |

\* **Entrega garantida.** Essas mensagens levam um `seq` crescente. A nuvem ignora `seq` já processado, processa o novo, grava `last_seq` e responde `ack`. O gateway só apaga da fila o que recebeu `ack`. Se o gateway reinstalado informar um `last_seq` menor que o salvo, a nuvem reinicia o contador.

Credenciais das impressoras (Access Code, API key) ficam cifradas na nuvem com AES-256-GCM. Elas só são decifradas para montar a mensagem `config`, que vai pelo canal TLS ao gateway dono daquela impressora.

## Comandos

```
Usuário → API: verifica permissão, capacidade suportada, commands_validated, gateway conectado,
          confirmação (cancelar/iniciar) e chave de idempotência
       → grava PrinterCommand(pending) + auditoria
       → hub → gateway → adaptador → impressora
       ← command_result (ok / recusado + motivo) → PrinterCommand(done/failed)
```

`commands_validated` só fica verdadeiro depois de duas coisas: uma **validação real** (o gateway conecta, lê o estado e confere as capacidades) e a confirmação do administrador de que os pré-requisitos do fabricante estão ativos (para a Bambu, LAN Only + Developer Mode).

## Componentes do backend

| Módulo | Função |
|---|---|
| `routers/` | REST: auth, gateways, printers, cameras, queue, materials, production, finance, ai, admin, reports |
| `services/gateway_hub` | Conexões ativas, requisições com `request_id` e timeout |
| `services/telemetry` | Normaliza o estado, detecta início, fim e falha de execução, baixa filamento, grava custos |
| `services/anomaly` | Regras conservadoras: desvio de temperatura persistente, progresso travado, erro reportado |
| `services/alerts`, `notify` | Alertas com recomendação; envio por app, Telegram, e-mail, WhatsApp e webhook conforme preferências |
| `services/scheduler` | Compatibilidade fila × máquina e sugestão de distribuição |
| `services/costing`, `analytics` | Custos estimados, KPIs e relatórios |
| `services/ai_assistant`, `ai_tools` | Claude com ferramentas que consultam o banco; ações viram propostas que exigem aprovação |
| `services/vision` | Recebe snapshots, pede análise e só alerta com 2 quadros seguidos de confiança ≥ 0,75 |
| `services/automation` | Regras de gatilho e ação por organização |
| `services/background` | Laço periódico: offline, estoque, pedidos atrasados, manutenção, limpeza |

## Decisões técnicas

| Decisão | Motivo |
|---|---|
| FastAPI + SQLAlchemy 2 + Alembic | Tipagem, WebSocket nativo, migrações versionadas |
| PostgreSQL | Relacional, JSONB para telemetria e configurações, backups maduros (`pg_dump`) |
| Redis opcional | Rate limit e fan-out; a API funciona sem ele (degrada para memória) |
| Um processo de API | O hub de gateways mantém sockets em memória. Para escalar horizontalmente: Redis pub/sub entre réplicas e afinidade de sessão no proxy (pendente) |
| WebSocket de saída no gateway | Funciona atrás de NAT/CGNAT e não exige portas abertas |
| Fila SQLite no gateway | Sobrevive a quedas de energia e reinícios; sem dependências externas |
| Fixação de certificado (TOFU) na Bambu | O certificado da impressora é autoassinado pela CA da Bambu; fixar a impressão digital evita ataques de intermediário sem desligar o TLS |
| Atualização do gateway assinada com Ed25519 | Um servidor comprometido não consegue instalar código no gateway sem a chave privada |
| Next.js App Router + Tailwind v4, saída standalone | PWA leve, imagem Docker pequena |
| Gráficos SVG próprios | Sem dependência pesada; paleta validada para daltonismo no fundo escuro; alternativa em tabela |
| Claude (modelo `claude-opus-5-5`, esforço `medium`, fallbacks automáticos do servidor) | Assistente com ferramentas e análise de imagem; sem chave, o modo local responde com consultas diretas |

## Isolamento multi-organização

Toda tabela de negócio tem `organization_id`. As consultas passam por `org_select` / `get_owned`, que filtram pela organização do usuário autenticado. O teste `test_multi_tenant_isolation` garante isso.
