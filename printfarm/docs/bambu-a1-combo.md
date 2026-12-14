# Conectar a Bambu Lab A1 Combo

O sistema usa a **interface local oficial** que a Bambu Lab oferece no modo LAN: MQTT com TLS na porta 8883, FTPS na porta 990 e a câmera na porta 6000. A autenticação usa o **Access Code** mostrado na tela da impressora. Nada é contornado: sem o Access Code ou com os modos abaixo desligados, a impressora recusa a conexão, e o sistema mostra a recusa.

> Os nomes exatos dos menus mudam conforme a versão do firmware. As instruções valem para firmwares de 2025 em diante, que têm o "Authorization Control".

## 1. Preparar a impressora

1. Conecte a A1 ao Wi-Fi da farm, na **mesma rede/VLAN do gateway**.
2. Na tela da A1, abra **Configurações → Rede / WLAN** e anote:
   - o **endereço IP** (reserve esse IP no roteador, por DHCP estático);
   - o **Access Code** (8 caracteres).
3. Ative o **LAN Only Mode** (Modo somente LAN).
4. Ative o **Developer Mode**. Ele aparece depois que o LAN Only é ligado. Sem ele, firmwares recentes aceitam leitura de estado de clientes de terceiros, mas **recusam comandos**.
5. Anote o **número de série**: fica em Configurações → Dispositivo, ou na etiqueta traseira (ex.: `03919A...`).

**Impacto do LAN Only:** a impressora deixa de usar a nuvem da Bambu. O Bambu Handy remoto e o envio pelo Bambu Studio via nuvem param. O envio pelo Bambu Studio na mesma rede (modo LAN) continua funcionando. Avalie isso antes de ativar.

## 2. Cadastrar no sistema

1. Confira se o gateway da farm está **Conectado** (Impressoras → Gateways).
2. Clique em **Procurar impressoras** no gateway. A A1 responde por SSDP com IP, modelo e número de série. Também dá para cadastrar manualmente.
3. Em **+ Cadastrar impressora**, preencha:
   - Modelo **A1** (o AMS lite é detectado sozinho pela telemetria);
   - adaptador **Bambu Lab (LAN)**;
   - o gateway;
   - IP, número de série e Access Code.
4. Salve. O Access Code é cifrado (AES-256-GCM) e não volta a aparecer na interface.

Em até ~10 s, a impressora passa de **Offline** para **Online**, mas só se o gateway recebeu um relatório real dela. Se continuar offline, o card mostra o motivo, por exemplo "No route to host" (IP errado ou impressora desligada) ou "MQTT recusou a conexão" (Access Code ou série incorretos).

## 3. Validar e liberar comandos

1. Abra a impressora e clique em **Validar conexão**. O gateway executa estas checagens:
   - **tls:** conexão TLS; a impressão digital do certificado fica fixada a partir daqui;
   - **mqtt:** autenticação com o Access Code;
   - **relatorio:** recebimento do estado (confirma o número de série);
   - **firmware:** versão;
   - **camera:** um quadro JPEG da porta 6000.
2. Se tls, mqtt e relatorio passarem, clique em **Liberar comandos** e confirme que o **LAN Only** e o **Developer Mode** estão ativos.
3. Os comandos (pausar, retomar, cancelar, luz, iniciar) passam a aparecer em **Controle remoto**. Se a impressora recusar um comando, o motivo aparece no registro de comandos. Normalmente a causa é o Developer Mode desligado.

## 4. Iniciar impressões (confirmar o esquema de URL)

Para iniciar uma impressão, o gateway envia o arquivo `.3mf` por FTPS e depois manda o comando `project_file` com uma URL. Firmwares diferentes aceitam esquemas diferentes:

| Esquema | Onde costuma funcionar |
|---|---|
| `ftp:///` (padrão para A1/P1) | A1, A1 mini, P1 |
| `file:///sdcard/` (padrão para X1) | X1 Carbon, X1E |
| `file:///mnt/sdcard/` | alguns firmwares mais novos |

Com um arquivo pequeno de teste: Fila → enviar para a A1 → acompanhe. Se a impressora recusar ou não começar, edite a impressora, troque o **Esquema da URL de início** e valide de novo. A escolha fica salva por impressora.

Use arquivos **fatiados para a A1** no Bambu Studio ou no OrcaSlicer: `.gcode.3mf` com a placa fatiada. O sistema confere o formato antes de enviar e recusa G-code de outra máquina.

## 5. Câmera

Em **Câmeras → + Adicionar câmera**, escolha o tipo **Bambu A1/A1 mini/P1 (JPEG via TLS porta 6000)** e selecione a impressora. As imagens:

- são capturadas pelo gateway **só durante a impressão** (o intervalo é configurável);
- vão para a nuvem pelo canal autenticado;
- são servidas na interface por links assinados que expiram em 5 minutos.

A análise de falhas por imagem, que precisa da `ANTHROPIC_API_KEY`, só gera **alerta** depois de 2 quadros seguidos com confiança ≥ 0,75. **Ela nunca pausa ou cancela a impressão sozinha:** quem decide é o operador.

## O que depende de validação no hardware real

Os itens abaixo seguem a documentação pública do modo LAN e a telemetria conhecida da Bambu, mas **precisam ser confirmados na sua A1 Combo**. Eles não foram testados em hardware durante o desenvolvimento:

- o esquema de URL de início aceito pelo seu firmware (item 4);
- os comandos com o Developer Mode do seu firmware;
- a câmera na porta 6000;
- o mapeamento dos slots do AMS lite (ams_mapping) para impressões multicor.
