# DXS notch and PC tools

DXS edition additions on top of Jarvis. Text the user sees is Brazilian
Portuguese.

## Island (`notch.py`, `island_art.py`)

A frameless, always-on-top drop of dark glass floating 8 px below the top edge
of the primary screen, shown without activation. `island_art.py` holds the
drawing (sphere, moving light, sky, ribbons, icons on motion), `notch.py` the
state, physics and layout. Size, corners, drop-in and swell follow damped
springs. The shadow is a real blur, recomputed only when the shape changes, and
light moves inside the glass. Text uses the DXS fonts in
`desktop_assets/fonts/` (cut from Saira, OFL). It is painted with QPainter, not
Qt WebEngine, because it is always on. Modes, in priority order:

- **Alert**: a due reminder with a swinging bell, sound rings, a countdown
  around it and two buttons: "Feito" and "Daqui a 10 min", which stores the
  reminder again ten minutes ahead. A click elsewhere on it also dismisses it.
- **Order**: a work order sheet (`order_sheet.py`), see "Work orders". It wins
  over everything except alerts and stays until answered or dismissed.
- **Tip** (`Tip`, `show_tip`): something Jarvis says on his own, with an icon,
  up to two lines and buttons. The time left runs around its close button and
  stops under the mouse. A newer tip of the same kind replaces the older one,
  an answer or the voice comes first, and it never shows over a full screen.
- **Panel** (the mouse resting 110 ms, or `Ctrl+Alt+J`): rows arrive one after
  another. Big clock with date and next reminder; weather tile with a living
  sky (opens the briefing); player on a blurred copy of the cover, with a wavy
  progress line that flattens when paused, or a button for the liked songs when
  there is nothing to play; five shortcuts that grow under the mouse like a dock
  (Meu dia, Painel, Tarefas, Lembrete, Curtidas); and the composer with
  microphone and send. It stays open while the composer has focus or text; Esc
  closes it. Lembrete leaves "me lembra de " ready to finish.
- **Reply**: what was heard and Jarvis's answer, each word rising into place,
  up to five lines, for spoken replies (the daemon prints `__DXS_SAY__:` lines)
  and typed questions. While waiting, a light runs around the edge. It lasts
  long enough to read (5 to 14 seconds) or until clicked, which opens Conversa.
- **Voice**: ribbons of light while listening or speaking.
- **Think**: a fast sphere, a light passing over the label and around the edge.
- **Bar**: sphere, clock whose digits roll, weather and temperature. A click
  opens the DXS panel.

While music plays, a second drop splits from the bar joined by a liquid neck
until they part. It carries the turning cover, a progress ring and an
equaliser, and stretches for 4.5 seconds to say the name of a new song. It
merges back when the island opens.

The light takes the cover's colours while music plays, the accent otherwise and
amber for reminders. The frame rate goes up to 125 a second only while
something moves, 30 with music and 20 at rest, and drops on slow machines so
painting never takes more than about half of one core. The window has two fixed sizes,
so it does not resize during animations; clicks beside the island are ignored.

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

### Themes (`island_themes.py`, `jarvis/utils/scenes.py`)

`dxs_island_theme` is one of `scenes.THEMES`. `auto` is the plain island, dressed
up for Christmas (1 to 26 December), Halloween (25 to 31 October) and Carnival.
`clima` follows the weather outside (sun, clouds, rain, storm, night). A theme
brings its colours, its glass and two layers drawn from the clock: one inside
the glass, under the content, and one on the edge. While a song plays the light
keeps the colours of the cover. A scene may lend a theme until the next scene.

A new theme takes over in 1.3 s (`island_effects.front`): ice closes in from the
ends, lava drips down, neon catches on the third try, snow piles up, the others
bloom from the middle. The two are drawn at once, each in its own part.

### Effects (`island_effects.py`)

Functions of the time since they began, with no state of their own.

- **Cover**: a new one turns over like a disc and its colour runs through the
  glass from the music drop.
- **Volume** (`dxs_volume`): `_VolumeWorker` reads the volume of the PC eight
  times a second and the island becomes a tank filled up to it for 1.7 s, only
  when it would otherwise be the plain bar. The same reading startles Pingo when
  a loud sound follows eight seconds of silence, at most once a minute.
- **Weather**: beads of rain, a flash every 23 s in a storm, and the sun at its
  real place between sunrise and sunset, golden for 45 minutes around them.
- **Elastic**: holding an empty part of the glass and pulling stretches it, less
  and less; it bounces back. A click counts on release, within 6 px.
- **Tips** may carry a `badge` in place of the icon (the spinning trophy, Pingo
  growing) or a `stage` in place of everything (the goal), and a `sound`.

### The whole screen (`screen_shows.py`, `dxs_shows`)

Entrances of the scenes, 1 to 4 s, transparent to the mouse, and the count
before a live, which a click or key cancels until it reaches zero. OBS is asked
first, so the count never ends in an error. Never over a full screen program.
`IslandTools.tour` plays every animation in a row with made-up names; it saves
and sends nothing.

### Sounds (`dxs_sounds.py`, `dxs_sounds`)

Made from sine waves, written once to a temporary folder and played by Windows
without waiting. Silent while Jarvis speaks or listens and in a quiet scene,
except for the scene's own sound, the count and reminders.

### Pingo (`island_pet.py`)

An original little creature at the end of the bar and beside the clock of the
open island (`dxs_pet`). He sleeps from 23:00 to 5:00 and after "vou dormir",
dances while music plays, listens, thinks, follows the mouse with his eyes and
is happy for a moment when clicked or when a trophy is won. He keeps the colours
of the theme, not of the cover. Over a video he eats popcorn, unless it is a
music clip.

Left alone in the plain bar, `PetLife` has him walk, yawn, juggle or swing under
the island every 45 to 140 s; anything that asks for him stops it.

`dxs_pet_wear` is a key of `OUTFITS`. `auto` dresses him for the game scene, the
festive theme, the night, the cold (15 degrees or less) or the work day (until
`dxs_leave_time`), in that order. Some outfits come with a trophy
(`life_log.CLOTHES_WON`). He has five stages (`life_log.STAGES`), from points
for requests, songs, tasks, days and playtime; growing is told once.

### Beat (`dxs_beat`)

While a song plays and the island is visible, `_BeatWorker` reads the volume
meter Windows keeps for Spotify, 30 times a second, and turns what is louder
than the recent average into a pulse. It measures volume, not frequencies, and
no sound is recorded. The equaliser, the light and Pingo follow it.

### Video (`jarvis/utils/media_sessions.py`, `dxs_video`)

The video playing in a browser or player comes from the media sessions Windows
keeps for the media keys (`winrt-Windows.Media.Control`), read every 1.5 s off
the GUI thread. While it plays it takes the place of the music in the drop, the
player, the colours and the beat, which follows the program that plays it. A
paused one stays in the player until there is music. Browsers report the position only when something changes,
so the time since the report is added. The outer buttons of the player jump ten
seconds; a page that refuses says so. By voice: pause, go on, jump and "que
vídeo é esse". A plain "pausa" means the video when Spotify is not playing.

With `dxs_video_fullscreen` the island stays, fainter, over a video in full
screen, which is told from a game by the program in front being the one that
plays the video. Without the library, or outside Windows, there is just no video.

### Lyrics (`jarvis/utils/lyrics.py`)

With `dxs_lyrics` on and Spotify connected, the music drop stretches to the line
being sung, lit up as it goes, on one row or two smaller ones. Without a line it
rests with the equaliser. Lines come from LRCLIB (an open, self-hostable
database): exact match first, then a search accepted only within 3 seconds of
the song's length. A video titled "artist - song" has its lyrics too
(`video_extras.song_of`). Only title, artist and length are sent, lines stay in memory.

## Beyond talking (`island_helper.py`, `jarvis/reply/quick_life.py`)

`quick_life.parse_life` understands these requests in Brazilian Portuguese
before the LLM, after work orders. What only the desktop can do travels as one
`DXS_ISLAND_PREFIX` stdout line, kept out of the activity log.

- **The screen**: the island fades for a moment and only the program window in
  front is captured. The picture is shown with the question, and reaches the
  hosted model only after "Pode olhar". A window of the company's system is
  never captured: its private script marks every page title with invisible
  characters (`PRIVATE_MARK`), and its `dxs-janelas` line lists further words.
  With no window to check, nothing is captured. The model is the best one the
  server lists that reads images (`VISION_PREFERENCE`).
- **Copied text** (`dxs_copy_help`): prose copied in another program gets a tip
  with Responder, Resumir and Traduzir. The text leaves only after the click,
  redacted and fenced as data. Nothing is offered for links, code, tables, short
  texts, dictation, Jarvis's own copies, private windows or during a quiet scene.
- **Files** (`find_files.py`): by kind, day and words in the name, from the
  user's folders and the Windows list of recent files. Names and dates only.
  "Abre" with one match opens it, otherwise the island lists up to five.
- **Windows**: halves, centre, maximised, minimised, or the desktop.
- **Scenes**: `jogo`, `foco`, `dormir` and `normal`. One action failing never
  stops the others, and the answer names only what happened. `dormir` offers to
  turn the PC off: only after a click, in 30 seconds, with a cancel button.
- **Notices** (`watchful.py`, `dxs_notices`): GPU at 83° or more, RAM at 93%,
  disk at 96%, each for three checks in a row and with its own pause; rain at
  `dxs_leave_time` on weekdays, once, in the hour before; finished downloads.
  Programs and scripts among the downloads offer only their folder, never "Abrir".
- **Manner** (`dxs_personality`): `mordomo`, `zoeiro` or `serio`, read at every
  reply, changes only the persona part of the system prompt.

### Tools (`island_tools.py`, `jarvis/reply/quick_tools.py`)

Parsed before the LLM, after the requests above.

- **Routines** (`routines.py`, `rotinas.json`): "quando eu falar X, ..." keeps up
  to eight steps, each one a request the PC answers by itself. Work orders and
  other routines are refused as steps.
- **Sums** (`sums.py`): percentages, arithmetic (never `eval`), units and
  currency at the last reference rate.
- **Notes and ideas** (`anotacoes.json`) and the **Wi-Fi password** (`wifi.py`)
  never join the conversation sent to the hosted model (`stays_here`). The
  password is only on the sheet.
- **What weighs** (`pc_doctor.heaviest`): programs with their processes added up.
  Closing one takes two clicks; Windows itself and Jarvis are never offered.
- **Tidying up** (`pc_doctor.look_for_mess`): equal files by content. Only copies
  inside Downloads may go, one of each always stays, and they go to the recycle
  bin after a click.
- **Colour and text of the screen** (`screen_picker.py`, `ocr.py`): over a still
  photo of the screen. The text is read by the reader of Windows, offline.
- **For the channel**: ideas, or title, description and tags, by the hosted model.
- **Life log** (`life_log.py`, `vida.json`): counts by day, for thirteen trophies,
  playtime and the look back. A game is known by the launcher folder it runs
  from, one minute at a time while in front.
- **Opening** (`dxs_opening.py`, `dxs_opening`): under four seconds, on the first
  start of the day, never over a full screen, skipped by a click or key.

A failure in any of them is told in the island and never ends the app.

### Around the PC (`island_world.py`, `jarvis/reply/quick_world.py`)

Parsed before the tools. `IslandWorld` hears the island (`video_seen`,
`state_seen`, `front_seen`) and keeps the watchers; each is off without
something to watch.

- **Music and video** (`dxs_video_pauses_music`): after two looks at a playing
  video Spotify's own media session is paused, and resumed two looks after the
  video stops, only when Jarvis paused it. Music started over the video wins.
- **Quieter** (`dxs_duck`): Spotify and the video's program go to 35% while
  Jarvis speaks, listens or takes dictation. `SoundKeeper` keeps the levels in
  `som.json` until they are given back, so a crash does not leave them low, and
  a level changed by the user meanwhile is respected.
- **Turning off**: always a minute ahead, with Cancelar. "Quando esse vídeo
  acabar" means the end of that title; another title counts at once near the
  end, otherwise only after 90 s, because ads change the title.
- **Moments** are notes of kind `momento`; one opens the YouTube page at its
  minute. **Summary**: the page is found by title, channel and length, then its
  captions go to the hosted model (`docs/llm_contexts.md` 15f).
- **Match** (`live_score.py`, `dxs_score`, `dxs_team`): every 45 s during a
  match, up to an hour apart otherwise. The first look is never news. A goal of
  the team is told even in a silent scene.
- **Steam** (`steam_watch.py`, `steam.json`): prices every six hours.
- **OBS** (`obs_client.py`): only on 127.0.0.1, with the port and password OBS
  itself keeps. Starting and ending the live wait for a click; scenes, clips,
  recording and the microphone do not. On the air, the bar shows a red light and
  the time.
- **Chat** (`live_chat.py`): the popout pages of Kick, Twitch and YouTube in one
  floating window with a profile of its own. No page is changed or scripted.
- **Alerts** (`stream_events.py`, `dxs_se_token`): the user's own StreamElements
  activities. The token is typed hidden, stays in the config and is not logged.
- **FPS** (`game_fps.py`, `dxs_fps`): read from RivaTuner's shared memory for
  the program in front in full screen; without it there is no number.

### Desk (`desk.py`, `desk_bar.py`, `desk_dock.py`, `desk_dash.py`, `jarvis/utils/desk_pc.py`)

`Desk` owns the parts around the island; each has its own switch.

- **Lightness**: a program covering the screen hides everything at once and
  stops every timer. The bar repaints when a fact it shows changes, at least
  once a minute; the dock has frames only under the mouse or while sliding; the
  quick panel reads and draws only while open. Windows is read by a worker
  every 2 s, never by the thread that paints. There is no keyboard or mouse hook.
- **Bar** (`dxs_bar`): two pieces of glass beside the island. Left: Jarvis (opens
  the panel), the window in front, the big lyrics when a song plays. Right:
  weather, network, volume (wheel changes it), battery, notices, day and clock
  (opens the quick panel). Network and notices open the panels of Windows
  itself; the icons of its tray are not copied. An AppBar strip keeps maximised
  windows below it and is given back when it is switched off or the app ends.
- **Dock** (`dxs_dock`, `dxs_dock_pins`): programs kept there, by default the
  ones pinned to the Windows taskbar, then the other open ones in the order they
  appeared. A click opens, brings the next window or minimises the only one; the
  middle button opens another; the right button lists windows and keeps or
  removes. It hides while any window overlaps its place and returns when the
  mouse rests 140 ms on the 3 px strip at the edge.
- **Windows taskbar** (`dxs_hide_taskbar`): only the auto-hide option of Windows.
  How it was is written to `barra-do-windows.json` and restored when switched
  off, at the end, or at the next start after a crash.
- **Quick panel** (`dxs_panel_shortcut`, clock, "abre o painel rápido"): month with
  reminder days marked, weather, song, volume of each program, PC meters. It
  closes when it loses the keyboard. A dragged volume sends one change at a time
  and only the newest waits.

### Big lyrics (`big_lyrics.py`)

The line being sung over the whole screen, laid out as a poster in one of four
ways, each word arriving in its share of the line, in the colours of the cover.
Words and background are drawn once per line and per song. It works with
`dxs_lyrics` off, refuses to open over a full screen program and closes by
itself when a game takes the screen. Click, Esc or the button closes it.

### Games (`jarvis/utils/game_watch.py`)

A program covering the screen is a game unless `NOT_GAMES` names it; one that
hides its name counts as a game. A maximised window with a title bar never
covers the screen. With a game in front the island takes one look in four at
video and song and stops following the volume. The hearing has its own rule, see
`listening.spec.md`.

### FPS test (`fps_check.py`, `jarvis/utils/fps_test.py`)

Two stretches of 45 s of the same scene, Jarvis open and closed, noted by
PresentMon 2.3.1 (Intel, MIT licence; only the file with the known SHA-256 runs,
and Windows asks the user first). A process of its own marks the stretches with
beeps, asks the app to close through a file and opens it again once nothing
covers the screen. A difference within the variation of the game itself is
reported as none. The numbers go to `logs/fps.txt`.

### Phone (`jarvis/utils/phone_bot.py`, daemon)

A Telegram bot of the user's own, polled by the daemon. The key is typed in the
island; one private chat is paired by a six digit code with five tries, and
nobody else is answered. Messages go through the same engine as the typed chat.
What was sent while the PC was off is dropped. Work orders and the Wi-Fi
password are refused there. The address of the API holds the key, so errors log
only their kind.

While a work order sheet is open none of these replaces it, and an answer that
arrives after its sheet was closed is dropped.

## DXS panel (`dxs_panel.py`, `dxs_ui.py`)

Clicking the island at rest, its big clock or the "Painel" shortcut (or a live
reply, which opens **Conversa**) toggles a frameless pane of the same dark
glass just below the island, which stays at rest while the panel is open. The
glass grows out of the island and its page arrives once it is nearly full
size; closing folds it back. It closes with Esc, the close button, a second
island click or a click outside, unless pinned. Nothing is painted above the
glass, so the island stays clickable.

`dxs_ui.py` holds the widgets, drawn with the kit of the island
(`island_art.py`) and the DXS fonts. Widgets that move derive from `Living`:
they run only while visible, at the rate their movement needs, and gauges stop
once they reach their value. The background is soft light, so it is painted
small and scaled up.

A dock at the bottom has one coloured tile per page, with a label and badges
for pending tasks and reminders. Tiles swell near the mouse and hop when
chosen, and a light slides to the current one. Each page lights the glass with
the colours of its tile, and its cards come in from the side the dock moved
to, leaning back and settling one after another. The pane under the mouse leans
up to 2.6 degrees towards it, with a light that follows (`dxs_ui.Depth`), and
lies flat again without leaving an effect behind. The light also follows the
hour (`hour_light`: dawn, noon, sunset, stars at night) and, while music plays,
the colours of the cover, with slow waves along the floor. Every header shows the title, the page's tools, Jarvis's live status, pin
and close. Pages:

- **Início**: greeting with the configured `dxs_user_name` (Windows user when
  empty). Jarvis's card has the sphere, the last exchange (or suggestions) and
  the composer, and opens Conversa. The clock sits under the living sky of the
  current weather and opens the briefing. Below, the player with Spotify
  volume, "Pra hoje" (next reminder and the first tasks, ticked in place) and
  CPU/RAM rings.
- **Conversa**: the panel conversation as bubbles, a welcome with suggestions
  while empty. Panel messages go through the shared chat
  (`ChatWindow._send_text`), so they are the same conversation as voice and
  the chat window. Voice and island exchanges are added too. The last 80
  messages are kept in `conversa_painel.json`.
- **Memória**: the graph memory as an animated radial map (read-only
  database access), with search and node details.
- **Tarefas**: a to-do list in `tarefas.json`, shared with the `taskList`
  tool, and a ring with how much of it is done.
- **Lembretes**: the same `reminders.json` as the `reminder` tool. The form
  has ready times and understands "10 min", "em 2 horas", "15:30", "9h" (a
  clock time) and "amanhã às 8h". The last hour empties like a timer.
- **Música**: big player, Spotify volume (per-app, `windows_pc`), requests
  and shortcuts sent as chat messages so the quick commands handle them.
- **Copiados**: local history of copied text (`copiados.json`, 60 entries
  plus pinned ones) as cards marked link, code or text, recorded by the
  desktop app while `dxs_clipboard_history` is on. Copies that carry a
  password-manager "do not record" clipboard format are skipped. Click copies
  again.
- **Meu PC**: CPU, RAM, NVIDIA GPU (`nvidia-smi`) and disk gauges with their
  recent history, heaviest processes, temp cleanup (files older than a day)
  and emptying the recycle bin, both behind a confirmation.
- **Cérebro**: the active provider, key check, chat and fast model choice
  (saved to config, then Jarvis restarts) and a direct AI test.
- **Configurações**: island theme with living samples, manner of speaking,
  dictation, notices, copied text help, lyrics and leaving time; name, weather city, football team, accent colour (applied
  live to the panel and the island), fullscreen hiding, voice and pace,
  briefing, Spotify, key, updates, data folder, restart and the version.

The panel never talks to the daemon, Spotify or Windows itself: the tray app
passes `PanelHooks`. The tray menu uses the same look (`style_menu`,
`MenuHeader`): main actions first, the rest under **🧰 Ferramentas**.

## Work orders (`work_orders.py`, `order_bridge.py`, `order_sheet.py`)

Optional link to the web system where the user opens and closes work orders.
It exists only while a private userscript (`sistema-os.user.js`) is in the
data folder. That file holds the address and the fields of the company's
system, so it never enters this repository; the code here only knows the
generic actions (`consultar`, `listar`, `abrir`, `lancar`, `anotar`,
`encerrar`, `executar`).

- **Private**: requests are recognised with plain rules on this PC. Speech that
  mentions a work order is handled before the intent judge and dropped from the
  transcript buffer; typed text is handled before redaction. Neither reaches a
  model, the dialogue memory, the diary or the log. The daemon prints one
  `__DXS_ORDER__:` line for the desktop. Unclear requests get an example, not a
  guess. Without the script, a clear request opens a sheet
  with "Ligar agora", which connects the system and goes on with the request.
- **Openings in one breath**: "abre uma O.S. pro 6000 trocar mangueira no setor
  de pintura" fills the equipment, the service and the box ("setor" and
  "oficina de" mean the box). What was not said stays empty in the form.
- **The bridge** listens on 127.0.0.1 only. Addresses start with a random key,
  and requests with a web `Origin` or a foreign `Host` are refused. A signed-in
  page of the system long-polls for work and does it right there, so it starts at
  once; when the user has something open in that page, a new tab does it instead.
  Either way it is in front, because a hidden page nearly stops. Jarvis never sees the password.
  Browsers nearly stop the timers of a hidden tab, so the script moves the ones
  of its working tab to a Worker. A request belongs to the one tab that took it;
  a page that is offered one says so at once (`abrindo`), otherwise it goes to
  another page. What is missing (install, update, sign in) is shown only when no
  page took the request for a few seconds, never while it is being done.
  The browser allows six connections to one address, so waiting pages must not
  use them up: one page waits at a time (a Web Lock in the script), a newer call
  sends the older one away, and so are old scripts (503).
- **Loader and code**: the userscript manager installs only the part above
  `DXS-CODIGO`. That loader asks the bridge for the rest (`codigo.js`) whenever a
  page opens, and again when `dxs-codigo` changes, so new code needs neither an
  update in the browser nor a reload. Only `dxs-versao` does; then the sheet
  leads to the manager, and "Já fiz isso" has an old page open a new one.
- **Signed in**: "Abrir o sistema" goes through a signed-in page when there
  is one, because the bare address signs the user out.
- **Straight to the system**: a new order, a service and a note are written
  without a confirmation, because the user looks at the order right after.
  When something is missing the sheet asks only for that, with "Ver tudo" for
  the whole form. Closing an order and marking services as done show what was
  found and wait for one click. Services are only marked in closed orders.
- **One pass**: `abrir` fills the form, saves, writes the note and adds the
  service inside the same order, in one tab, telling the sheet what it is doing
  (`andamento`). The order then stays open in front. Something that
  did not get in is told together with the number of the order, never as
  "nothing was written", and is added to that order, never to a second one.
- **No duplicates**: a second click sends nothing while a write runs, a reload
  of the working tab does not repeat it, and when the system answers that the
  equipment already has an order, the sheet offers that one.
- **Hidden tab**: the grid does not see field changes without the focus, so the
  script writes the row itself and checks it before saving.
- **Meter**: the system fills the km or hours of the equipment. When it has
  none, the order goes with 0 and the sheet says so.
- **Notes**: every new order gets its "prognóstico" in Observações, in capitals:
  what was said, or the service when nothing was. A note on an existing order
  (`anotar`) is added below what is already written there, never over it.
- **Notices**: the notice that the equipment has scheduled maintenance only
  informs, so the script accepts it and the sheet shows it after the opening.
  Any other message of the system stops the request.
- **Names**: driver, box, type, service, reason, cause and destination can be
  said by code or by name. Names are looked up in the system's own lists; with
  several matches the sheet lists them and nothing is chosen for the user. A
  name found once is remembered in the browser, since that search is slow.
- **Services**: every new order has one, and more can be added later. The type
  of the order comes from `dxs-abertura` when it was not said. Reason and
  cause are always sent: when not said, the usual pair comes from the private
  script (`dxs-servico`), or the cause that the service itself names
  (`dxs-causas`). Another reason without a cause opens the form instead
  of borrowing the usual cause.
- **Writes happen once.** The script notes the write before pressing save; if
  the page reloads or times out it only reads the system again. The result
  shown is what was read back, and an unknown result says so and asks the user
  to check. Written orders and errors are listed in `ordens_jarvis.jsonl`.
- **Installing**: "Sistema de O.S." in Configurações copies the newest
  downloaded script to the data folder and opens it in the browser, where the
  userscript manager installs and updates it from the bridge.
  Until the script has called once from the browser, the waiting sheet leads to
  the installation instead of the system.

## Morning briefing (`briefing_overlay.py`, `desktop_assets/briefing/`, `jarvis/utils/briefing.py`)

The weather tile and the "Meu dia" shortcut in the island, the sky card on the panel's
Início page, "Ver o Bom dia agora" in Configurações and the tray item open it full screen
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
opens the island until it is answered or times out. Clock times that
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
