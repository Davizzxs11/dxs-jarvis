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

- `mediaControl`: `play` searches the Spotify Web API (limit 1) and starts the
  track, or the album, artist or playlist as a context, on the active device,
  else the computer; with no device it opens the Spotify app and waits up to
  twelve seconds. Needs Premium and the user's own developer app (Client ID,
  PKCE, redirect `http://127.0.0.1:8765/callback`, tokens in
  `spotify_token.json`); an `invalid_grant` refresh discards the token and asks
  to reconnect. Without a connection `play` opens a Spotify search. Media keys
  cover play/pause, next, previous and stop; the playing Spotify track is read
  from its window title.
- `setVolume`: master or per-program volume and mute through the Windows
  audio session API. A program must be producing sound to be found.
- `sendWhatsApp`: opens WhatsApp with the chat and text filled in; the user
  presses Enter. Names resolve through `whatsapp_contacts` (accent-insensitive
  fuzzy match); unknown names open the message without a chat. Falls back to
  WhatsApp Web when the app is missing.

All Windows calls live in `jarvis/utils/windows_pc.py`; other platforms get a
backend that reports the action as unsupported.

## Groq

`jarvis/dxs.py` seeds the Groq connection once (`dxs_seed_version`) and the
desktop asks for the API key at startup while it is missing, checking it
against Groq before saving. On HTTP 429 the OpenAI-compatible backend repeats
the request once with `llm_fallback_model` (automatic on Groq: the fast model).
