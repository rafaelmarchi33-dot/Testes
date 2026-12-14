# Backup e recuperação

## O que precisa de backup

| Item | Onde | Como |
|---|---|---|
| Banco PostgreSQL (tudo o que é cadastro, histórico, telemetria e auditoria) | volume `pgdata` | `deploy/backup.sh` (pg_dump) |
| Arquivos enviados e imagens das câmeras | volume `storage` ou bucket S3 | `deploy/backup.sh` (tar) ou versionamento do bucket |
| `.env`, **principalmente `ENCRYPTION_KEY` e `SECRET_KEY`** | servidor | cofre de senhas, fora do servidor |
| Chave privada de atualização do gateway | fora da nuvem | cofre de senhas |

> Sem a `ENCRYPTION_KEY` original, as credenciais das impressoras (Access Codes, API keys) que estão no backup **não podem ser decifradas**. Seria preciso redigitá-las.

O gateway não precisa de backup: a configuração vem da nuvem. Se o equipamento for perdido, gere um novo código de pareamento e reinstale.

## Backup automático

```bash
# no servidor, no diretório printfarm/
deploy/backup.sh /srv/backups
crontab -e
15 3 * * * cd /opt/m2m-printfarm/printfarm && BACKUP_KEEP_DAYS=14 deploy/backup.sh /srv/backups >> /var/log/m2m-backup.log 2>&1
```

O script faz o seguinte:

1. gera `db.dump` no formato custom do pg_dump;
2. gera `storage.tar.gz` com os arquivos;
3. gera `SHA256SUMS`;
4. **valida** o dump (`pg_restore --list`);
5. apaga backups mais antigos que `BACKUP_KEEP_DAYS`.

**Copie `/srv/backups` para fora do servidor**, por exemplo com `rclone sync /srv/backups remote:m2m-backups` para S3, B2 ou Google Drive. Um backup que fica só no mesmo disco não protege contra perda do servidor.

## Restauração

```bash
deploy/restore.sh /srv/backups/20260101-031500
# digite RESTAURAR para confirmar
```

O script faz o seguinte:

1. confere os checksums;
2. para `api` e `web`;
3. recria o banco e restaura o dump;
4. restaura os arquivos;
5. sobe os serviços de novo; a API aplica as migrações pendentes ao iniciar.

Os gateways reconectam sozinhos e reenviam o que estava na fila offline deles.

## Recuperação em um servidor novo

1. Instale o Docker e clone o repositório na mesma versão (ou mais nova) do backup.
2. Restaure o `.env` do cofre, com a **mesma `ENCRYPTION_KEY`**.
3. `docker compose up -d postgres redis` e depois `deploy/restore.sh <backup>`.
4. Aponte o DNS para o novo IP. O Caddy emite o certificado.
5. Os gateways continuam com o mesmo token e reconectam quando o DNS propagar.

## Teste de recuperação (faça a cada trimestre)

O procedimento foi testado no desenvolvimento: um `pg_dump` do banco em uso foi restaurado em um banco vazio. As contagens de impressoras, auditoria e versão de migração bateram com as do original. A telemetria do restaurado tinha uma linha a menos porque o gateway continuou gravando depois do dump, como esperado. Repita em produção restaurando num servidor separado e confira:

- login funciona;
- impressoras, pedidos e histórico aparecem;
- `GET /api/health` está ok;
- um gateway de teste conecta.
