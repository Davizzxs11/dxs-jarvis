# DXS notch and PC tools

DXS edition additions on top of Jarvis. Text the user sees is Brazilian
Portuguese.

## Notch (`notch.py`)

A frameless, always-on-top bar at the top centre of the primary screen. It
never takes focus. Collapsed it shows the DXS mark, the clock and the
assistant activity (waveform while listening or speaking, spinner while
thinking, a soft dot when idle). Hover or click expands it into a panel with
the Portuguese date, the current weather for the detected location
(Open-Meteo, refreshed every 20 minutes), the Spotify track with previous,
play/pause and next buttons, the activity label and the next reminder. It
collapses shortly after the pointer leaves.

While Spotify plays (its window title holds the track) the collapsed bar
widens, a record spins beside the DXS mark, an equaliser animates on the
right (Jarvis activity takes that spot while it listens, thinks or speaks)
and the centre alternates every six seconds between the clock and the song
title, scrolling with faded edges when it does not fit. The border pulses
softly. The expanded panel shows the equaliser beside the scrolling track.

`notch_enabled` creates it at launch and it replaces the floating face; the
tray offers "Mostrar barra DXS" to bring it back. `notch_accent_colour`
accepts `#rrggbb` and falls back to the DXS violet. With
`notch_hide_in_fullscreen` it hides while the foreground window covers the
whole monitor, except during a reminder alert.

## Reminders

`reminder` writes to `reminders.json` next to the database (file lock,
atomic replace). The desktop `ReminderWatcher` checks every five seconds,
marks due reminders as fired so each alerts once, and drops fired entries
after a day. An alert plays the system sound, shows a tray notification and
expands the notch for twelve seconds or until clicked. Clock times that
already passed today mean tomorrow.

## PC tools (`jarvis/tools/builtin/pc_control.py`)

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
