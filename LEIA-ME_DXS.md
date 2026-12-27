# DXS Jarvis

Seu assistente de voz no PC, baseado no projeto aberto [isair/jarvis](https://github.com/isair/jarvis) e adaptado pela DXS.

## Como abrir

1. Coloque esta pasta num lugar fixo, por exemplo `Documentos\DXS-Jarvis`.
2. Dê dois cliques em **ABRIR_DXS_JARVIS.bat**.
   - Na primeira vez ele instala tudo sozinho (uns 3 GB, de 5 a 15 minutos) e cria o atalho **DXS Jarvis** na Área de Trabalho.
   - Se o Windows mostrar "O Windows protegeu o computador", clique em **Mais informações** e depois em **Executar assim mesmo**.
3. Na primeira abertura ele pede a **chave da Groq** (a IA grátis):
   - clique no botão para abrir o site, entre (dá para usar a conta Google), clique em **Create API Key** e copie a chave;
   - cole na janela e clique em **Testar e salvar**.
4. Espere o modelo de voz baixar (só na primeira vez). Quando a barra no topo mostrar "Diga “Jarvis”", é só falar.

## O que falar

- "Jarvis, que horas são em Tóquio?"
- "Jarvis, como tá o clima?"
- "Jarvis, pausa a música", "próxima música", "procura Matuê no Spotify"
- "Jarvis, abaixa o som do Chrome", "Spotify em 40", "muta o Discord"
- "Jarvis, manda no WhatsApp pra minha mãe que eu chego às 8"
- "Jarvis, me lembra de tomar água daqui a 30 minutos", "quais são meus lembretes?"
- "abre o canal do Cap Joga no YouTube no meu Chrome", "toca X no YouTube", "abre o Instagram"
- "fecha a aba do YouTube", "fecha o Discord"

## Spotify (tocar a música que você pedir)

Com conta **Premium**, o Jarvis dá play direto. Conecte uma vez: botão direito na barra → **🎵 Conectar Spotify** e siga os 5 passos da janela (criar um app grátis no painel do Spotify, colar o Redirect URI `http://127.0.0.1:8765/callback`, copiar o Client ID e clicar em Conectar). A conexão vale por 6 meses; quando expirar, o Jarvis avisa e você conecta de novo.

## A ilha no topo

A ilha é uma gota de vidro escuro que flutua no topo, com a esfera do Jarvis, a hora e o clima.

- **Passe o mouse** (ou aperte **Ctrl + Alt + J** de qualquer lugar) para abrir: relógio grande, clima com céu animado, player com a capa, atalhos e a caixa **"Pergunte ao Jarvis…"**.
- **Atalhos**: Meu dia, Painel, Tarefas, Lembrete (já deixa o "me lembra de" escrito) e Curtidas (toca suas músicas curtidas).
- **Música tocando**: uma segunda gota se separa da ilha com a capa girando e o equalizador. Quando troca de música, ela estica e mostra o nome. As luzes pegam a cor da capa.
- **Digite ali** e aperte Enter: a resposta aparece na própria ilha, palavra por palavra. Clique nela para abrir a conversa.
- **Microfone**: o Jarvis escuta na hora, sem precisar dizer "Jarvis".
- **Lembrete na hora certa**: o sino toca com dois botões, **Feito** e **Daqui a 10 min**.
- Some quando um jogo ou vídeo está em tela cheia. Botão direito abre o menu.

## O que mais ele faz

- **Enxerga a tela**: "que erro é esse?", "o que tá escrito na tela?". Ele mostra a janela que vai olhar e só manda pra IA quando você clica em **Pode olhar**. Janela do sistema da empresa ele não captura.
- **Cenas**: "modo jogo" (abre Discord e Steam, baixa a música, ilha neon, sem avisos), "modo foco" (fecha o Discord e te chama em 50 minutos), "vou dormir" (pausa a música e pergunta se desliga o PC), "modo normal" volta tudo.
- **Temas da ilha**: "tema neon", "tema gelo", "tema lava", "tema natal", "tema halloween", "tema carnaval", "tema copa", "tema clima" (muda com o tempo lá fora) e "tema padrão". No automático, a ilha se veste sozinha no Natal, Halloween e Carnaval.
- **Jeito de falar**: "modo zoeiro", "modo sério", "modo mordomo".
- **Janelas**: "Chrome na esquerda e Spotify na direita", "maximiza o Excel", "minimiza tudo".
- **Arquivos**: "cadê a planilha que mexi ontem?", "abre a planilha de cadastros", "acha o pdf do contrato". Procura pelo nome e pela data, só no seu PC.
- **Copiou, ele ajuda**: ao copiar um texto, a ilha oferece **Responder**, **Resumir** ou **Traduzir**. O texto só vai pra IA quando você clica.
- **Letra da música**: com o Spotify conectado, a letra aparece na gota da música, no tempo certo. Vem do LRCLIB, então nem toda música tem.
- **Avisos sozinho**: placa de vídeo quente, memória ou disco no limite, chuva na sua hora de sair e download pronto.
- **Ditado**: segure **Ctrl + Win**, fale e solte. O texto sai onde estiver o cursor, em qualquer programa. Precisa de microfone.

- **Acompanha o vídeo**: tocou um vídeo no navegador, a ilha mostra o título, o canal, a capa e quanto falta, pega as cores dele e pulsa com o som. No player, **-10** e **+10** pulam 10 segundos. "Pausa o vídeo", "volta 30 segundos", "que vídeo é esse?". Em tela cheia ela fica bem de leve por cima; em jogo, some. O que dá pra fazer depende de cada site.
- **Rotinas suas**: "quando eu falar cheguei, abre o Spotify, abre o Discord e toca minhas curtidas". Depois é só falar "cheguei". "Minhas rotinas" mostra todas e "esquece a rotina cheguei" apaga.
- **Contas**: "quanto é 15% de 380", "50 dólares em reais", "10 km em milhas".
- **Anotações**: "anota aí: comprar cabo HDMI", "anota essa ideia: …", "o que eu anotei sobre cabo?", "minhas ideias".
- **Pro canal**: "me dá ideias de vídeo sobre ETS2", "faz título, descrição e tags pro vídeo sobre…".
- **PC**: "por que o PC tá lento?", "faz uma faxina", "qual a senha do Wi-Fi?", "qual meu IP".
- **Da tela**: "pega cor" copia o código da cor onde você clicar, "copia o texto da tela" lê o pedaço que você marcar, tudo no seu PC.
- **Jogos e conquistas**: "quanto joguei essa semana?", "minhas conquistas", "minha retrospectiva".
- **Pingo**: o bichinho da ilha. Dorme à noite, dança com a música e pula quando você clica nele. "Esconde o Pingo" tira ele.
- **Abertura DXS**: toca na primeira vez que o Jarvis liga no dia. Um clique pula. "Mostra a abertura" repete.

### Frescuras

Fala **"mostra as frescuras"** (ou clica em **Ver todas as animações**, nas Configurações) e ele passa todas, em pouco mais de um minuto.

- **Ilha elástica**: segura num pedaço vazio dela, puxa e solta.
- **Volume líquido**: mexeu no volume do PC, a ilha enche até ele.
- **Temas**: o gelo fecha pelos lados, a lava escorre, o neon liga piscando.
- **Clima de verdade**: gota no vidro quando chove, clarão na tempestade, e o sol anda pela ilha na hora certa, com o céu queimando no nascer e no pôr do sol.
- **Gol**: a bola cruza a ilha, estufa a rede e o placar vira.
- **Pingo**: sozinho ele passeia, boceja, faz malabarismo e se balança embaixo da ilha. Come pipoca no vídeo e se assusta com barulho alto. "Guarda-roupa do Pingo" mostra as roupas e a fase dele. "Põe a coroa no Pingo", "tira a roupa do Pingo". Algumas vêm com as conquistas. Ele evolui em 5 fases conforme você usa o Jarvis.
- **Tela toda**: "modo jogo", "modo foco" e "vou dormir" têm uma entrada de 2 a 4 segundos. O clique passa por elas e não aparecem sobre jogo em tela cheia. Antes da live tem 3, 2, 1, e um clique cancela.
- **Sons DXS**: "desliga os sons" tira todos.

### Vídeo, jogo e live

- **Vídeo e música**: começou um vídeo, o Spotify para. Acabou, a música volta. Se você der play por cima, ele deixa os dois. E o som baixa enquanto o Jarvis fala ou te ouve.
- **Desligar no fim**: "desliga o PC quando esse vídeo acabar". Um minuto antes a ilha avisa, com **Cancelar**. Também "desliga o PC em 30 minutos" e "cancela o desligamento".
- **Marca esse momento**: guarda o vídeo e o minuto. "Meus momentos" abre no ponto certo.
- **Resume esse vídeo**: lê a legenda do YouTube e resume. Vídeo sem legenda ele avisa que não dá.
- **Letra em clipe**: se o título do vídeo for "artista - música", a letra aparece também.
- **Gols**: "meu time é o Corinthians". A ilha comemora cada gol. "Placar" mostra o jogo de hoje.
- **Steam**: "me avisa quando o Forza baixar de preço", "quanto tá o Forza na Steam", "jogos vigiados".
- **OBS**: "vai pra cena jogo", "clipa isso", "começa a gravar", "muta o microfone", "como tá a live". Entrar ao vivo e encerrar pedem um clique. Precisa ligar uma vez no OBS: **Ferramentas, Configurações do servidor WebSocket, Ativar**. Pro clipe, também **Configurações, Saída, Buffer de replay**.
- **Chat na tela**: "meu canal da Kick é Fulano" e depois "mostra o chat". Vale pra Kick, Twitch e YouTube.
- **Alertas da live**: "liga os alertas da live" e cola o JWT Token do StreamElements. Novo seguidor, inscrito e doação aparecem na ilha.
- **FPS**: "mostra o FPS". Precisa do MSI Afterburner aberto, com o RivaTuner.

### Barra, dock e painel rápido

- **Barra no topo**: programa aberto de um lado da ilha, e do outro clima, rede, volume, avisos e relógio. A rodinha do mouse em cima do volume muda ele.
- **Dock**: seus programas embaixo, os mesmos que estão fixados na barra do Windows, mais os que estão abertos. Botão direito mantém, tira ou fecha. Quando uma janela precisa do espaço ele se esconde, e volta se você encostar o mouse na beirada de baixo.
- **Painel rápido**: clique no relógio, ou **Ctrl + Alt + D**. Calendário, clima, música, volume de cada programa e uso do PC.
- **Letra grande**: "mostra a letra grande", ou a notinha na barra. A letra toma a tela toda com as cores da capa. Clique ou Esc fecha.
- **Barra do Windows**: fica como está. "Esconde a barra de tarefas" usa a opção do próprio Windows, e "mostra a barra de tarefas" devolve.
- **No jogo**: com um jogo em tela cheia, tudo isso some e para de desenhar, e a voz sai da placa de vídeo. Ele demora um pouco mais pra te entender, e volta ao normal quando o jogo fecha.
- **Teste de FPS**: "faz o teste de FPS". Ele mede o seu jogo com o Jarvis aberto e fechado e te fala a diferença. Dura uns 3 minutos e o Windows pede permissão pro medidor, o PresentMon da Intel.

### Celular

"Liga o celular" mostra o passo a passo: você cria um bot seu no Telegram, de graça, cola a chave na ilha e manda pro bot o código que aparecer. Só o seu celular é atendido, e só com o PC ligado. O que passa por ali passa pelo Telegram, então O.S. e senha do Wi-Fi ele só faz no PC. A chave do bot e o token da live ficam só neste PC: não mande pra ninguém.

Tudo isso liga e desliga em **Configurações**, no painel.

## Painel DXS

**Clique na ilha** para abrir o painel (clique de novo, aperte Esc ou clique fora para fechar; o 📌 deixa ele fixo). Ele nasce da própria ilha, e embaixo fica o menu com os ícones de cada tela:

- **Início**: a esfera do Jarvis com a última resposta e a caixa para escrever ou falar, o relógio com o céu do clima (clique para ver o Meu dia), a música, o que tem pra hoje (dá para marcar as tarefas ali mesmo) e o PC.
- **Conversa**: o chat completo, junto com o que você falou por voz.
- **Memória**: o mapa do que o Jarvis lembra de você. Clique num ponto para ver os detalhes.
- **Tarefas** e **Lembretes**: crie, marque e apague. Pela voz também: "Jarvis, adiciona a tarefa…", "me lembra de… em 20 minutos".
- **Música**: player grande, volume do Spotify e pedidos.
- **Copiados**: tudo que você copiou com Ctrl+C; clique para copiar de novo. Fica só no seu PC e dá para desligar no botão "Guardar o que eu copio".
- **Meu PC**: processador, memória, placa de vídeo e disco ao vivo, os programas mais pesados e limpeza rápida.
- **Cérebro**: qual IA está em uso, a chave, os modelos e um teste direto.
- **Configurações**: seu nome, a cor do Jarvis e outros ajustes.

## Sistema de O.S. (opcional)

Com o seu arquivo particular `sistema-os.user.js` instalado, o Jarvis trabalha no sistema de ordens de serviço usando o seu login já aberto no navegador:

- "consulta a O.S. 12345"
- "tem O.S. aberta do 6000?"
- "abre uma O.S. corretiva pro 6000, condutor 10000, box 5, serviço trocar óleo do motor"
- "abre uma O.S. pro 6000 verificar vazamento no setor de pintura, prognóstico vazamento no cárter"
- "coloca o serviço consertar pneu na O.S. 12345"
- "coloca o serviço trocar mangueira na O.S. 12345 corretiva vazamento"
- "coloca nas observações da O.S. 12345 vazamento no cárter"
- "encerra a O.S. 12345 às 15:30"
- "executa os serviços pendentes da O.S. 12345"

Condutor, box, tipo e serviço podem ser pelo código ou pelo nome. Sem falar motivo e causa, o serviço vai com os mais comuns, que ficam no seu arquivo particular. O prognóstico vai em Observações; sem falar, ele usa o próprio serviço. **Abrir, lançar serviço e anotar vão direto**, e a O.S. nova fica aberta na sua frente. Se faltar alguma coisa, a ilha pergunta só o que falta. Encerrar e executar serviços ainda pedem um clique. Esses pedidos são entendidos no seu PC e não passam pela IA da nuvem.

**Para instalar:** baixe o arquivo, abra o painel, vá em Configurações e clique em **Sistema de O.S.** O navegador abre a tela do Tampermonkey: confirme a instalação. Esse arquivo tem dados da empresa: não publique nem mande para ninguém.

## Bom dia, Jarvis

Clique em **Meu dia** ou no clima, na ilha (ou no céu do Início do painel, ou em **☀ Bom dia, Jarvis** no menu). Funciona a qualquer hora. A tela inteira vira um palco: os pontos se juntam numa esfera que se mexe com a voz do Jarvis, e cada assunto ganha um cartão próprio.

- **Clima** com céu animado, próximas horas e a semana
- **Lembretes e tarefas** numa linha do tempo
- **Dólar e euro** com o gráfico do último mês
- **Notícias** com foto e mais manchetes para clicar
- **Jogos de hoje**, com o seu time primeiro
- **PC** e **música**

No fim aparece tudo junto e a esfera vira o microfone. **Esc** fecha, **M** silencia, **→** pula.

Em Configurações do painel você escolhe a **cidade do clima**, o **seu time**, a **voz** (Faber, Cadu ou Jeff) e o **ritmo** da fala. As fontes das notícias ficam em Todas as configurações → ⚡ DXS.

## Atualizações

Ao abrir, o DXS Jarvis confere se tem versão nova e pergunta antes de atualizar. Também dá para procurar na hora: botão direito na barra → **🔄 Procurar atualização**. A atualização mantém sua chave, seus lembretes e a instalação.

## Ajustes

Clique com o botão direito no ícone do Jarvis perto do relógio do Windows e abra **⚙️ Configurações** (ou a tela Configurações do painel):

- **⚡ DXS**: cor da barra, esconder em tela cheia e os **contatos do WhatsApp** (um por linha: `mãe -> 5511999999999`, com 55 e DDD).
- **🔌 LLM Provider**: troca o modelo da Groq ou a chave.

## Limites

- Música: pausar/próxima/anterior funcionam em qualquer player. "Toca tal música" precisa do Spotify Premium conectado; sem conectar, ele só abre a busca.
- WhatsApp: a mensagem abre pronta, você aperta Enter para enviar.
- A Groq grátis tem limite diário. Quando o modelo principal bate o limite, o Jarvis passa sozinho para um modelo menor.
- A memória de longo prazo usa busca por palavras (a Groq não tem "embeddings").
