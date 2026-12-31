# YouTube → MP3

Aplicativo local para Windows que baixa o áudio de vídeos do YouTube e converte para MP3
(com capa e tags), usando **yt-dlp** + **ffmpeg**. Tudo fica dentro desta pasta — nada é
instalado no sistema.

## Instalação (só ao baixar do GitHub)

As bibliotecas e o ffmpeg não ficam no repositório. Com Python 3 e Node.js instalados, faça uma
vez, na pasta do projeto:

1. Instale o yt-dlp e o mutagen na pasta `vendor`:

   ```powershell
   python -m pip install --target vendor -r requirements.txt
   ```

2. Baixe o **ffmpeg essentials** em <https://www.gyan.dev/ffmpeg/builds/>, extraia e copie
   `ffmpeg.exe` e `ffprobe.exe` (pasta `bin`) para `tools\ffmpeg\` (crie a pasta se não existir).

## Como abrir

Dê dois cliques em **`Iniciar YouTube MP3.bat`**.

Também dá para abrir pelo terminal, nesta pasta:

```powershell
python app.py
```

## Como usar

1. Copie o link do vídeo (ou vários, um por linha) e cole na caixa **LINKS DO YOUTUBE**.
2. Clique em **Adicionar à fila** (ou pressione `Ctrl+Enter`).
3. Ajuste as opções, se quiser:
   - **Pasta de destino** — por padrão, a subpasta `MP3` desta pasta.
   - **Qualidade do MP3** — 320 kbps (melhor), 256, 192 ou 128 kbps.
   - **Baixar playlist completa** — marque para baixar uma playlist inteira ou um canal.
     Sem esta opção, links de playlist/canal são recusados com uma mensagem explicando.
   - **Inserir capa e tags** — embute a miniatura do vídeo e as informações (título, artista, URL).
   - **Cookies do navegador** — só é necessário se o YouTube pedir login ou acusar
     "confirme que você não é um robô". Escolha o navegador em que você está logado no YouTube.
4. Clique em **Iniciar downloads**. O progresso aparece na fila; ao terminar, o status fica
   **Concluído** e o MP3 está na pasta escolhida (**Abrir pasta** abre-a).
5. **Cancelar** interrompe o item atual e os itens ainda não iniciados.
6. **Detalhes técnicos** (no rodapé) mostra o log do yt-dlp; ele abre automaticamente se você
   selecionar um item com erro.

### Exemplos de links aceitos

- `https://www.youtube.com/watch?v=...`
- `https://youtu.be/...`
- `https://www.youtube.com/shorts/...`
- `https://music.youtube.com/watch?v=...`
- `https://www.youtube.com/playlist?list=...` (marcar "Baixar playlist completa")

## Se algo der errado

| Problema | O que fazer |
|---|---|
| "Sign in to confirm you're not a bot" / pede login | Em **Cookies do navegador**, escolha o navegador onde você está logado no YouTube (ex.: Microsoft Edge) e tente de novo. Feche o navegador se ele reclamar de banco de dados em uso. |
| Vídeo indisponível / privado / restrito por idade | O link não está acessível sem login; use cookies ou outro vídeo. |
| Erro após mudança no YouTube | Clique em **Atualizar yt-dlp** (canto superior direito), feche e abra o aplicativo. |
| Muitos erros de uma vez | Veja **Detalhes técnicos** e selecione o item com erro para ler a mensagem. |

O yt-dlp é atualizado com frequência porque o YouTube muda com frequência. O botão
**Atualizar yt-dlp** baixa a versão mais recente para a pasta `vendor`.

## Estrutura da pasta

```
app.py                     aplicativo (Tkinter)
Iniciar YouTube MP3.bat    atalho para abrir sem janela de console
requirements.txt           versões do yt-dlp e do mutagen para a instalação
vendor/                    yt-dlp e mutagen (Python) — não apague
tools/ffmpeg/              ffmpeg e ffprobe locais — não apague
_cache/                    cache do yt-dlp (scripts solucionadores de desafios) — pode apagar
MP3/                       pasta de destino padrão
```

Requisitos no computador: Python 3 (com Tkinter) e Node.js — ambos já estão instalados
nesta máquina. O Node.js é usado pelo yt-dlp para resolver os desafios JavaScript do YouTube
e obtém o script solucionador (`ejs:github`) automaticamente na primeira execução.

## Observações

- O aplicativo baixa apenas o áudio e já o converte em MP3; os arquivos de vídeo intermediários
  são removidos automaticamente.
- Use para conteúdo que você tem o direito de baixar (seus próprios vídeos, domínio público,
  Creative Commons ou conteúdo cujo download seja permitido). Baixar conteúdo protegido pode
  violar os Termos de Serviço do YouTube e direitos autorais.
- Testado nesta máquina com yt-dlp 2026.12.12, ffmpeg 9.1, Python 3.14 e Node v26:
  download real, conversão para MP3 320/192 kbps, capa embutida e tags verificadas;
  a fila da interface foi validada de ponta a ponta.
