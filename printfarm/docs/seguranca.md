# Segurança

## Autenticação

- **Senhas:** Argon2id. Mínimo de 10 caracteres, com maiúsculas, minúsculas e número.
- **Bloqueio:** depois de 5 tentativas erradas, a conta fica bloqueada por 15 minutos (HTTP 423). Há também um limite de 20 tentativas de login por IP a cada 5 minutos.
- **Tokens:**
  - o **access token** JWT vale 30 minutos;
  - o **refresh token** é aleatório, guardado só como hash e **rotativo**: cada uso gera um novo e invalida o anterior;
  - trocar a senha encerra **todas** as sessões.
- **Tempo real:** o WebSocket da interface (`/ws/ui`) usa o access token, de vida curta.
- **Primeira configuração:** a tela `/setup` funciona uma única vez.

## Autorização (RBAC)

| Perfil | Acesso |
|---|---|
| Administrador | Tudo, inclusive usuários, integrações, gateways e auditoria |
| Operador | Frota, fila, produção, comandos, filamentos, manutenção (sem financeiro e auditoria) |
| Financeiro | Visualização geral + financeiro |
| Consulta | Somente leitura (sem financeiro e auditoria) |

Dá para conceder permissões extras por usuário. A API confere a permissão em cada rota. A interface só esconde o que o usuário não pode usar; ela não é a barreira de segurança.

## Isolamento entre organizações

Todo registro de negócio pertence a uma organização. As consultas filtram pela organização do usuário, e acessar um ID de outra organização retorna 404. Coberto pelo teste `test_multi_tenant_isolation`.

## Credenciais das impressoras e integrações

- Access Codes, API keys e segredos de integração são cifrados com **AES-256-GCM** usando a `ENCRYPTION_KEY`.
- Eles **nunca voltam** pela API; a interface mostra só "configurado".
- São decifrados só para montar a configuração enviada ao gateway dono da impressora, pelo canal TLS autenticado.
- No gateway, a configuração fica em `/var/lib/m2m-gateway` com permissão 600, acessível apenas ao usuário de serviço.

## Gateways

- O pareamento usa um código de uso único que expira em 30 minutos.
- O token do gateway é guardado só como SHA-256 e pode ser revogado. A revogação derruba a conexão na hora.
- O gateway só abre conexões de **saída**.
- O gateway executa apenas comandos para capacidades que o adaptador declarou como suportadas.
- **Bambu:** o TLS é obrigatório. A impressão digital do certificado é fixada na primeira conexão e conferida em todas as seguintes. Se mudar, a conexão é recusada.
- **Atualizações remotas:** exigem assinatura Ed25519 válida e o SHA-256 conferido. Sem chave pública instalada, são recusadas.
- **systemd:** o serviço roda com usuário próprio, `NoNewPrivileges`, `ProtectSystem=strict` e escrita só nos diretórios do gateway.

## Ações críticas

| Ação | Proteção |
|---|---|
| Qualquer comando à impressora | Permissão `printers.control` + capacidade suportada + conexão validada + pré-requisitos confirmados pelo administrador |
| Cancelar / iniciar impressão | Confirmação explícita (sem ela: HTTP 428) |
| Excluir impressora, revogar gateway, apagar usuário | Confirmação na interface; auditoria |
| Ações propostas pela IA | Viram "propostas" que um humano aprova ou rejeita; a IA nunca executa sozinha |
| Detecção visual de falha | Gera alerta com recomendação; **nunca** pausa ou cancela automaticamente |

Comandos são idempotentes: a mesma chave de idempotência não reenvia o comando.

## Imagens das câmeras

As imagens ficam no armazenamento privado. A interface recebe **URLs assinadas que expiram em 5 minutos**, vinculadas à organização. Não existe URL pública de câmera.

## Auditoria

Login, falhas de login, criação e alteração de impressoras, comandos, gateways, usuários, integrações, aprovações de IA e atualizações ficam registrados com usuário, IP e data. Consulte em **Configurações → Auditoria**.

## Transporte e cabeçalhos

- HTTPS obrigatório em produção (a API não inicia sem `PUBLIC_URL` https). O Caddy emite e renova os certificados e envia HSTS.
- Cabeçalhos da interface:
  - Content-Security-Policy restritiva;
  - `X-Frame-Options: DENY`;
  - `nosniff`;
  - `Referrer-Policy`;
  - `Permissions-Policy`.
- O CORS fica restrito a `CORS_ORIGINS`.

## Operação

- Guarde `ENCRYPTION_KEY`, `SECRET_KEY` e a chave privada de atualização num cofre, fora do servidor.
- **Rotacionar `SECRET_KEY`:** invalida todas as sessões; os usuários fazem login de novo.
- **Rotacionar `ENCRYPTION_KEY`:** exige redigitar as credenciais das impressoras e integrações. Não existe recifragem automática.
- Mantenha o sistema operacional do Raspberry Pi atualizado (`unattended-upgrades`).
- Coloque impressoras e gateway numa VLAN separada da rede de convidados.
