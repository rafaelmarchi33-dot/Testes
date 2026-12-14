# M2M Edge Gateway: instalação e operação

O gateway é o agente local da farm. Ele roda em um **Raspberry Pi 5** (Raspberry Pi OS 64-bit) ou em um **mini PC Linux** (Debian/Ubuntu) ligado na mesma rede das impressoras. Uma conta pode ter vários gateways, por exemplo um por galpão.

## Requisitos

- Python 3.11+ (já vem no Raspberry Pi OS Bookworm e no Ubuntu 24.04).
- Rede cabeada de preferência, na **mesma sub-rede** das impressoras. A descoberta SSDP da Bambu não atravessa roteadores.
- Saída para a internet na porta 443 até o domínio da nuvem. Nenhuma porta de entrada é necessária.
- Opcional: `ffmpeg` para câmeras RTSPS (Bambu X1). O instalador já instala.

## 1. Criar o gateway na nuvem

Em **Impressoras → Gateways**, informe um nome (ex.: "Raspberry Pi 5 – Galpão 1") e clique em **Gerar código de pareamento**. O painel mostra um **código de pareamento**. Ele vale por 30 minutos e serve uma única vez.

## 2. Instalar no Raspberry Pi / mini PC

```bash
git clone <repositório> && cd <repositório>/printfarm/gateway
sudo ./deploy/install.sh --cloud https://SEU_DOMINIO --code CODIGO-DO-PAINEL
```

O instalador faz o seguinte:

- instala os pacotes do sistema (python3-venv, ffmpeg);
- cria o usuário de serviço `m2m-gateway`, sem login;
- instala o agente em `/opt/m2m-gateway`, com dados em `/var/lib/m2m-gateway` (permissão 600 no arquivo de configuração);
- faz o pareamento e ativa o serviço systemd `m2m-gateway`, que reinicia sozinho e tem sandbox: `ProtectSystem`, `NoNewPrivileges` e caminhos de escrita restritos.

Para conferir:

```bash
systemctl status m2m-gateway
journalctl -u m2m-gateway -f
sudo -u m2m-gateway /opt/m2m-gateway/venv/bin/m2m-gateway status
```

Na nuvem, o gateway aparece como **Conectado** com host, IP, versão e métricas.

### Alternativa: Docker (mini PC)

```bash
docker build -t m2m-gateway printfarm/gateway
docker run --rm -v m2m-gw:/data m2m-gateway enroll --cloud https://SEU_DOMINIO --code CODIGO
docker run -d --name m2m-gateway --restart unless-stopped --network host -v m2m-gw:/data m2m-gateway
```

`--network host` é necessário para a descoberta SSDP e para alcançar as impressoras na LAN.

## 3. Comandos úteis

| Comando | Função |
|---|---|
| `m2m-gateway discover` | Procura impressoras na rede (Bambu por SSDP; Moonraker e OctoPrint por HTTP) |
| `m2m-gateway test-printer --adapter bambu_lan --host 192.168.1.50 --serial 0309... --access-code 12345678 --model A1` | Testa uma impressora localmente, sem a nuvem |
| `m2m-gateway test-printer --adapter moonraker --host 192.168.1.60` | Testa Klipper/Moonraker |
| `m2m-gateway test-printer --adapter octoprint --host 192.168.1.70 --api-key ...` | Testa OctoPrint |
| `m2m-gateway status` | Mostra a nuvem configurada, o ID e a fila offline pendente |
| `m2m-gateway pins` | Lista os certificados TLS fixados por impressora (`--forget ID` remove um) |

A descoberta também pode ser disparada pela nuvem: **Gateways → Procurar impressoras**.

## Funcionamento sem internet

Telemetria, eventos e capacidades vão para uma fila SQLite (`/var/lib/m2m-gateway/outbox.db`). Quando a conexão volta, o gateway reenvia tudo **na ordem**, e a nuvem descarta o que já tinha recebido. Comandos não são enfileirados: sem conexão, a nuvem recusa o comando e avisa.

## Revogar ou substituir um gateway

- **Revogar:** em Gateways, clique em **Revogar**. O token deixa de valer na hora e a conexão é encerrada com o código 4003.
- **Trocar o hardware:** gere um novo código de pareamento para o mesmo gateway e rode `enroll` no novo equipamento. O token antigo é invalidado.

## Atualização remota assinada

O gateway só instala uma atualização se o SHA-256 conferir **e** a assinatura Ed25519 for válida para a chave pública gravada nele. Sem chave pública, atualizações remotas são recusadas.

```bash
# uma vez: gerar as chaves (guarde a privada fora do servidor cloud)
python tools/sign_update.py keygen /caminho/seguro/update_key.pem
# → imprime a chave pública; em cada gateway:
echo "<chave pública>" | sudo tee /etc/m2m-gateway/update_public_key

# a cada versão
pip wheel --no-deps -w dist .
python tools/sign_update.py sign /caminho/seguro/update_key.pem dist/m2m_gateway-0.2.0-py3-none-any.whl 0.2.0
# publique o .whl em uma URL HTTPS e envie:
curl -X POST https://SEU_DOMINIO/api/gateways/<id>/update -H "authorization: Bearer <token de admin>" \
     -H 'content-type: application/json' -d '{"version":"0.2.0","url":"https://.../m2m_gateway-0.2.0-py3-none-any.whl","sha256":"...","signature":"..."}'
```

O gateway instala o pacote, encerra e o systemd o reinicia já na nova versão. A ação fica registrada na auditoria.

## Solução de problemas

| Sintoma | Causa provável |
|---|---|
| Gateway "Desconectado" e log com `4001` | Token inválido: refaça o `enroll` com um código novo |
| Log com `4003` | Gateway revogado no painel |
| Impressora "Offline: No route to host" | IP errado, impressora desligada ou em outra VLAN |
| Bambu "certificado mudou" | A impressora apresentou outro certificado TLS (troca de placa, reset ou **outro equipamento no mesmo IP**). Confira fisicamente; se for legítimo: `sudo systemctl stop m2m-gateway`, `sudo -u m2m-gateway /opt/m2m-gateway/venv/bin/m2m-gateway pins --forget <ID da impressora>`, `sudo systemctl start m2m-gateway` |
| Comandos recusados pela Bambu | LAN Only / Developer Mode desligado (ver docs/bambu-a1-combo.md) |
