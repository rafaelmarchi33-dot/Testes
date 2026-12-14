# Manual do administrador

Guia de uso do MIND2MATTER 3D PRINT FARM OS. Para instalar, veja [instalacao.md](instalacao.md) e [gateway.md](gateway.md).

## Conceitos

- **Gateway:** o computador da farm (Raspberry Pi ou mini PC) que conversa com as impressoras. Tudo o que a nuvem sabe de uma impressora vem dele.
- **Online:** a impressora respondeu ao gateway nos últimos 2 minutos. Fora isso, ela aparece **Offline com o motivo**. O sistema nunca mostra "online" sem confirmação.
- **Real × Estimado:** a etiqueta **Real** marca o que foi medido ou registrado. **Estimado** marca o que foi calculado, como custo e consumo de filamento.
- **Comandos liberados:** a impressora aceita comandos remotos só depois de **Validar conexão** + **Liberar comandos**.

## 1. Primeiro acesso

1. Abra `https://SEU_DOMINIO/setup` e crie a organização e o administrador.
2. Em **Configurações → Geral**, confira o nome, o fuso horário e a moeda. Em **Financeiro → Parâmetros de custo**, ajuste o preço do kWh, a mão de obra por hora, os impostos, a taxa de marketplace e a margem para falhas. Eles entram nos custos estimados.
3. Em **Usuários**, crie as contas da equipe com o perfil certo: Operador, Financeiro ou Consulta.
4. No celular ou iPad, abra o site e use **Adicionar à tela de início** para instalar como app.

## 2. Conectar o gateway

1. **Impressoras → Gateways**: digite um nome e clique em **Gerar código de pareamento**.
2. No Raspberry Pi: `sudo ./deploy/install.sh --cloud https://SEU_DOMINIO --code CÓDIGO`.
3. Em segundos, o gateway aparece como **Conectado**, com host, IP, versão, CPU, memória e disco.

Se o código expirar (30 min), clique em **Novo código**. Para desligar um gateway perdido ou trocado, clique em **Revogar**.

## 3. Cadastrar uma impressora

1. No card do gateway, clique em **Procurar impressoras**. As impressoras Bambu (via SSDP), Moonraker e OctoPrint encontradas na rede aparecem com IP e modelo. Também dá para cadastrar manualmente.
2. Clique em **+ Cadastrar impressora** e preencha os campos:
   - **Nome e modelo:** o modelo preenche o volume de impressão e a potência.
   - **Adaptador:**
     - Bambu Lab (LAN);
     - Klipper/Moonraker;
     - OctoPrint.
     Creality, Anycubic e Elegoo com Klipper ou OctoPrint usam esses adaptadores.
   - **Gateway, IP e porta.**
   - **Credenciais:**
     - Bambu: número de série + Access Code;
     - OctoPrint: API key;
     - Moonraker: em geral não precisa.
   - **Custos (opcional):** preço de compra, vida útil em horas, potência e manutenção por hora. Eles são usados na depreciação e no custo por peça.
3. Salve. A impressora fica **Offline** até o gateway confirmar a comunicação.
4. Abra a impressora → **Validar conexão**. Confira o relatório: conexão, autenticação, estado, firmware e câmera.
5. Se a validação passou, clique em **Liberar comandos** e confirme os pré-requisitos do fabricante.

Para a A1 Combo, siga [bambu-a1-combo.md](bambu-a1-combo.md).

**Modo manutenção:** na página da impressora, ele tira a máquina da fila automática sem apagar nada.

## 4. Configurar uma câmera

1. **Câmeras → + Adicionar câmera**.
2. Escolha o tipo:
   - **Bambu A1/A1 mini/P1:** JPEG pela porta 6000. Usa o Access Code já cadastrado.
   - **Bambu X1:** RTSPS pela porta 322. Exige ffmpeg no gateway, que o instalador já coloca.
   - **URL de snapshot:** para webcam do Moonraker/OctoPrint ou câmera IP com URL de JPEG.
3. Escolha a impressora, o intervalo entre capturas e, se quiser, ative o **monitoramento por IA**, que exige a chave da Claude.
4. Use **Capturar** para testar.

As capturas acontecem **só durante a impressão**. A IA só cria alerta depois de **2 quadros seguidos** com confiança ≥ 75%, e **nunca pausa a impressão sozinha**: o alerta traz a imagem e a recomendação, e a decisão é do operador.

## 5. Cadastrar filamentos

1. **Filamentos → + Material**: tipo (PLA, PETG...), marca, cor, diâmetro e estoque mínimo em gramas.
2. **+ Bobinas**: material, quantidade, peso líquido, preço por bobina, data da compra, fornecedor e lote.
3. Para indicar o que está na máquina, edite a bobina e escolha **Carregada na impressora** e o **Slot AMS**.

Durante a impressão, o consumo previsto no arquivo fatiado é descontado da bobina carregada quando a execução termina (valor **estimado**). Abaixo do estoque mínimo, o sistema avisa. A aba **Estoque por material** mostra o total disponível.

## 6. Produção: do pedido à peça

1. **Produtos:** cadastre cada peça com o arquivo fatiado padrão, o tempo e o filamento por unidade, as peças por placa e o preço de venda.
2. **Pedidos → + Novo pedido:** cliente, canal (venda direta, Mercado Livre, Shopee, site), itens e prazo. Use **Gerar lote de produção e trabalhos** para criar os trabalhos na fila.
3. **Fila de impressão:**
   - Use **+ Novo trabalho** ou envie um arquivo (G-code/3MF). Tempo, filamento e material são lidos do arquivo.
   - **Distribuir automaticamente** sugere a melhor máquina para cada trabalho, considerando: online, sem manutenção, formato compatível, material, cor e bico.
   - Revise a sugestão e use **Enviar** / **Enviar agora**. O gateway baixa o arquivo por um link assinado, confere o SHA-256 e o envia à impressora.
   - Iniciar uma impressão sempre pede confirmação.
4. **Produção:** acompanhe lotes e unidades (aprovadas ou refugadas) e rastreie cada peça.

## 7. Acompanhar os trabalhos

- **Dashboard:** máquinas online, imprimindo, concluídas hoje, taxa de sucesso, horas, filamento, custo, pedidos, gateways e alertas. Use os filtros de período, máquina e material.
- **Impressoras:** cards em tempo real com progresso, temperaturas e tempo restante. Na página de uma impressora, as abas são:
  - Telemetria (gráfico);
  - Câmera;
  - Capacidades;
  - Histórico de execuções;
  - Eventos;
  - Comandos.
- **Controle remoto:** pausar, retomar e cancelar (cancelar pede confirmação). Cada comando mostra o resultado devolvido pela impressora.
- **Alertas:** o sino no topo e **Inteligência Artificial → Alertas** cobrem conexão perdida, erro da impressora, temperatura fora do alvo, progresso parado e falha visual. Cada alerta traz uma recomendação.
- **Notificações externas:** configure Telegram, e-mail ou WhatsApp em **Integrações** (use **Enviar teste**) e escolha os eventos em **Configurações → Minhas notificações**.

## 8. Inteligência Artificial (M2M AI Factory)

Pergunte em português, por exemplo:

- "quais máquinas estão paradas?"
- "o que termina na próxima hora?"
- "quanto filamento gastamos hoje?"
- "quais pedidos estão atrasados?"
- "qual o custo de 20 unidades do produto X?"

As respostas vêm de consultas ao banco. Quando a IA sugere uma ação, como distribuir a fila ou pausar uma máquina, ela aparece em **Ações** para um humano **aprovar ou rejeitar**. Sem `ANTHROPIC_API_KEY`, o assistente funciona em **modo local**, com respostas diretas às perguntas mais comuns.

## 9. Manutenção

**Manutenção** traz planos padrão (limpeza, lubrificação, correias, bico, calibração) por horas, ciclos ou dias. Quando um plano vence, o sistema gera alerta e tarefa. Registre cada serviço feito, com peças e custo: isso zera o contador do plano.

## 10. Financeiro e relatórios

- **Financeiro:** custo por execução (material, energia, depreciação, mão de obra, falhas), despesas, margem por produto e o **simulador de preço**. Os valores são estimados a partir dos parâmetros cadastrados.
- **Relatórios:** produção, consumo, falhas, custos e uso das máquinas, exportados em **CSV, Excel, PDF ou JSON**.

## 11. Automações

Em **Configurações → Automações**, combine um gatilho com uma ação:

- **Gatilhos:**
  - concluída;
  - falhou;
  - máquina livre;
  - estoque baixo;
  - gateway offline;
  - pedido atrasado;
  - manutenção.
- **Ações:**
  - notificar;
  - verificar fila;
  - aumentar prioridade;
  - gerar tarefa de manutenção;
  - sugerir envio do próximo trabalho.

Nenhuma automação inicia impressões sozinha. O envio sempre passa por aprovação.

## 12. Segurança do dia a dia

- Cada pessoa usa a própria conta. Não compartilhe a conta de administrador.
- Revise **Configurações → Auditoria** periodicamente.
- Quando alguém sair da equipe: **Usuários → desativar**. As sessões da pessoa caem na hora.
- Confirme que o backup diário está rodando ([backup.md](backup.md)).
