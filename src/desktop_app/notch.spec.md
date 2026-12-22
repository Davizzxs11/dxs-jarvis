# DXS notch and PC tools

DXS edition additions on top of Jarvis. Text the user sees is Brazilian
Portuguese.

## Notch (`notch.py`)

A frameless, always-on-top island at the top centre of the primary screen,
shown without activation. Its size follows damped springs (a small
overshoot, then it settles) and a soft glow surrounds it. Modes, in priority
order:

- **Alert**: a due reminder opens it with a swinging bell, the text and a
  countdown line; a click dismisses it.
- **Panel** (hover, a click, or `Ctrl+Alt+J` from anywhere): rows fade in one
  after another: the Portuguese date and the weather (Open-Meteo, every 20
  minutes); the music card (cover, title scrolling when long, artist,
  progress with times, previous / play-pause / next drawn as vector icons,
  hover growth and a ripple on press); the activity label and next reminder;
  and the composer ("Pergunte ao Jarvis…") with a microphone and a send
  button. It stays open while the composer has focus or text; Esc closes it.
- **Live activity**: what was heard and Jarvis's answer, typed out with a
  caret, for spoken replies (the daemon prints `__DXS_SAY__:` lines) and for
  questions typed in the island; thinking dots while an answer is pending.
  It lasts long enough to read (5 to 14 seconds) or until clicked.
- **Collapsed**: DXS mark (or the cover / a spinning record while music
  plays), the clock with a blinking colon alternating every six seconds with
  the song title, and on the right the activity (waveform while listening or
  speaking, bouncing dots while thinking, a breathing dot when idle) or the
  music equaliser. It widens for music and again while Jarvis is active.

The glow and border take the cover's colour while music plays and violet
otherwise (amber for reminders). A light sweeps the border every seven
seconds; while thinking a conical gradient rotates around it.

Typed questions go through the shared chat conversation (the chat window is
created hidden if needed) and the answer comes back to the island. The
microphone writes `__DXS_LISTEN__` to the daemon, which opens an eight-second
follow-up window so speech needs no wake word.

Music data comes from the Spotify API when connected (title, artist, cover,
progress, every three seconds), otherwise from the Spotify window title.

`notch_enabled` creates it at launch and it replaces the floating face; the
tray offers "Mostrar barra DXS" to bring it back. `notch_accent_colour`
accepts `#rrggbb` and falls back to the DXS violet. With
`notch_hide_in_fullscreen` it hides while the foreground window covers the
whole monitor, except during a reminder or a live activity.

## DXS panel (`dxs_panel.py`, `dxs_ui.py`)

Clicking the island header (or a live reply, which opens **Conversa**)
toggles a frameless panel just below the island. While it is open the island
stays collapsed. It closes with Esc, the close button, a second island click
or a click outside, unless pinned. It slides down and fades in; pages slide
in and their cards appear one after another.

A navigation rail (animated selection pill, hover ghost, badges for pending
tasks and reminders, live Jarvis status) switches between:

- **Início**: time-of-day greeting with the configured `dxs_user_name`
  (Windows user when empty), clock, date and weather, a composer (text and
  microphone), the last messages, the current song with controls and Spotify
  volume, and cards for reminders, tasks and CPU/RAM.
- **Conversa**: the panel conversation as bubbles, suggestions while empty.
  Panel messages go through the shared chat (`ChatWindow._send_text`), so
  they are the same conversation as voice and the chat window. Voice and
  island exchanges are added too. The last 80 messages are kept in
  `conversa_painel.json`.
- **Memória**: the graph memory as an animated radial map (read-only
  database access), with search and node details.
- **Tarefas**: a to-do list in `tarefas.json`, shared with the `taskList`
  tool.
- **Lembretes**: the same `reminders.json` as the `reminder` tool. The form
  understands "10 min", "em 2 horas", "15:30", "9h" (a clock time) and
  "amanhã às 8h".
- **Música**: big player, Spotify volume (per-app, `windows_pc`), requests
  and shortcuts sent as chat messages so the quick commands handle them.
- **Copiados**: local history of copied text (`copiados.json`, 60 entries
  plus pinned ones), recorded by the desktop app while
  `dxs_clipboard_history` is on. Copies that carry a password-manager
  "do not record" clipboard format are skipped. Click copies again.
- **Meu PC**: CPU, RAM, NVIDIA GPU (`nvidia-smi`) and disk gauges, heaviest
  processes, temp cleanup (files older than a day) and emptying the recycle
  bin, both behind a confirmation.
- **Cérebro**: the active provider, key check, chat and fast model choice
  (saved to config, then Jarvis restarts) and a direct AI test.
- **Configurações**: name, voice and pace, city and football team, accent colour (applied live to the panel and the
  island), fullscreen hiding, clipboard history, Spotify, key, updates, data
  folder and restart.

The panel never talks to the daemon, Spotify or Windows itself: the tray app
passes `PanelHooks`. The tray menu uses the same look (`style_menu`,
`MenuHeader`): main actions first, the rest under **🧰 Ferramentas**.

## Morning briefing (`briefing_overlay.py`, `desktop_assets/briefing/`, `jarvis/utils/briefing.py`)

"☀ Meu dia" in the island's date row, "☀ Bom dia, Jarvis" on the panel's
Início page, the button in Configurações and the tray item open it full screen
on the monitor under the mouse. The island hides meanwhile.

**Data.** `collect_briefing_data` runs every source in parallel off the UI
thread and reports each one through `progress(name, ok)`, which lights its
label in the opening. A source that fails only drops its own segment.

- Weather, Open-Meteo: `dxs_city` (geocoded, Brazil first, "Cidade, Estado"
  picks the state) or the detected location. Now, the next hours and the week.
  The island uses the same `fetch_weather`.
- Dollar and euro, Frankfurter: last reference rate, change and past month.
- Football, ESPN scoreboard: today's matches in known competitions, `dxs_team`
  always first. Women's and youth matches of the same competitions are left out.
- News, `dxs_news_feeds` (RSS or Atom): three spoken headlines with photo and
  five more to read, alternating feeds, without shopping posts or items older
  than 48 hours. Downloads are capped in size and only http(s) links pass.
- PC numbers, today's reminders and pending tasks.

**Script.** `build_briefing` returns ordered segments: greet (with the next
holiday within ten days), weather, week, agenda, money, news, headlines,
games, pc, music, close. Wording varies on every run.

**Stage.** `WebStage` shows a local page in Qt WebEngine. A Content Security
Policy blocks the network, pictures travel as data URIs, feed text is inserted
as text and links open only when they are http(s). Events go in as
`dxs.<name>(payload)` and actions come back as `__DXS__` console lines. The
opening writes the greeting while points assemble into a sphere; it lasts at
least 3.2 seconds after the page is ready. Then each subject gets a card with
its own art and colour, and afterwards circles the sphere as a small label. At
the end every card is on screen, the sphere becomes the microphone and answers
show as the caption. Slow machines get fewer points and no shadows.

**Voice.** Sentences go to the daemon with `__DXS_SPEAK__:{"id","text"}`. It
answers `__DXS_SPOKE__:{"id","outcome"}`: first `started` with the exact
`seconds` and the loudness `levels` (25 a second), which drive the caption and
the sphere, then the final outcome, which brings the next card.
`__DXS_PREPARE__:{"text"}` renders the next sentence ahead of time and
`__DXS_HUSH__` stops the voice. With no voice, sentences advance on an estimate
of about 16 characters a second. Esc closes, M mutes, → or Space skips.

## Voice (`jarvis/output/tts.py`, `jarvis/output/speech_pt.py`)

Piper renders whole replies with a pause between sentences and plays them with
a large device buffer. For Portuguese voices `speakable_pt` spells out
numbers, times, money and units with the right gender and respells brands and
acronyms. Only the synthesiser sees that text. Configurações → Voz do Jarvis
picks the voice (Faber, Cadu, Jeff; downloaded on first use) and the pace;
`__DXS_VOICE__:{"model_path","length_scale"}` applies it at once and a sample
line plays.

## Punctuation

Middle dots and long dashes are never used as separators in the DXS
interface. `plain_separators` rewrites them in model replies and news
headlines, leaving code and links alone.

## Reminders

`reminder` writes to `reminders.json` next to the database (file lock,
atomic replace). The desktop `ReminderWatcher` checks every five seconds,
marks due reminders as fired so each alerts once, and drops fired entries
after a day. An alert plays the system sound, shows a tray notification and
expands the notch for twelve seconds or until clicked. Clock times that
already passed today mean tomorrow.

## PC tools (`jarvis/tools/builtin/pc_control.py`)

`taskList` adds, lists, completes and removes tasks in `tarefas.json`.

- `mediaControl`: `play` searches the Spotify Web API (top ten results, ranked
  against the request: title and artist words, remixes and covers only when
  asked for, Spotify order on ties) and starts the
  track, or the album, artist or playlist as a context, on the active device,
  else the computer; with no device it opens the Spotify app and waits up to
  twelve seconds. Needs Premium and the user's own developer app (Client ID,
  PKCE, redirect `http://127.0.0.1:8765/callback`, tokens in
  `spotify_token.json`). `liked` plays the user's Liked Songs (first 50 saved
  tracks), `my_playlist` matches only the user's own playlists (score 80+) and
  `playlist` tries them before a public search; both need the library scopes,
  and an older connection without them is asked to reconnect. An
  `invalid_grant` refresh discards the token and asks
  to reconnect. Without a connection `play` opens a Spotify search. Media keys
  cover play/pause, next, previous and stop; the playing Spotify track is read
  from its window title.
- `setVolume`: master or per-program volume and mute through the Windows
  audio session API. A program must be producing sound to be found.
- `sendWhatsApp`: opens WhatsApp with the chat and text filled in; the user
  presses Enter. Names resolve through `whatsapp_contacts` (accent-insensitive
  fuzzy match); unknown names open the message without a chat. Falls back to
  WhatsApp Web when the app is missing.

- `closeWindow`: closes a browser tab whose title matches (cycling the
  window's tabs with Ctrl+Tab until found, then Ctrl+W) or the front tab, or
  asks a program's windows to close (WM_CLOSE, so unsaved work is asked
  about). Quick commands: "fecha a aba do YouTube", "fecha o YouTube" (a
  site means its tab), "fecha o Discord" (an app).
- `openWeb`: opens a YouTube channel (handle read from YouTube's channel
  search page), a YouTube video (first result, which autoplays), a YouTube or
  Google search, a known site or any domain, in the named browser (Chrome,
  Edge, Firefox, Opera, Brave from their install paths) or the default one.
  Spotify, Discord, Steam and WhatsApp open as apps unless a browser is named,
  with the site as fallback. Nothing found opens the matching search page.

All Windows calls live in `jarvis/utils/windows_pc.py`; other platforms get a
backend that reports the action as unsupported.

## Quick music commands (`jarvis/reply/quick_commands.py`)

Before the LLM, the reply engine checks for short Brazilian Portuguese music
commands ("pausa", "próxima", "música anterior", "continua", "toca X", "coloca
a playlist X", "que música é essa") and open requests ("abre o canal X no
YouTube no meu Chrome", "toca X no YouTube", "pesquisa X no YouTube/Google",
"abre o Instagram", "abre site.com"), with the wake word and politeness
stripped; the song keeps the user's own spelling, accents included. A match runs on the PC (Spotify Web API when connected, otherwise
media keys or a Spotify search), answers in Portuguese, is spoken and added
to the dialogue memory, and spends no model quota. Anything else goes to the
LLM unchanged.

## Reply language

Replies follow the configured voice: a Piper voice named `pt_BR-…` makes
replies Brazilian Portuguese, `en_…` English; Chatterbox is English.

## Groq

`jarvis/dxs.py` seeds the Groq connection once (`dxs_seed_version`) and the
desktop asks for the API key at startup while it is missing, checking it
against Groq before saving. On HTTP 429 the OpenAI-compatible backend repeats
the request once with `llm_fallback_model` (automatic on Groq: the fast model).
