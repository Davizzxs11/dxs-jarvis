"""DXS edition tools: music, volume, WhatsApp and reminders on the user's PC.

All four act only on this computer. They return raw facts for the reply
engine; the system prompt turns them into the spoken answer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional
from urllib.parse import quote

from rapidfuzz import fuzz, process

from ...debug import debug_log
from ...utils.reminders import ReminderStore, parse_due, reminders_path
from ...utils.windows_pc import PcControlError, get_pc_backend, normalise_name
from ..base import Tool, ToolContext
from ..types import ToolExecutionResult

_MEDIA_ACTIONS = ("play_pause", "next", "previous", "stop")
_KINDS = ("track", "playlist", "my_playlist", "liked", "album", "artist")


def _fail(text: str) -> ToolExecutionResult:
    return ToolExecutionResult(success=False, reply_text=text)


class MediaControlTool(Tool):
    @property
    def name(self) -> str:
        return "mediaControl"

    @property
    def description(self) -> str:
        return (
            "Music on this PC. 'play' starts a specific song, artist, album or playlist on "
            "Spotify (e.g. 'toca Matuê É Sal', 'play my workout playlist'). Also play/pause, "
            "next, previous, stop for any player, and what is playing on Spotify. "
            "NOT for volume; that is setVolume."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["play"] + list(_MEDIA_ACTIONS) + ["now_playing"],
                    "description": (
                        "play starts 'query' on Spotify (any request to play or put on "
                        "a song, artist, album or playlist); play_pause toggles playback; "
                        "next/previous change track; now_playing reports the current track."
                    ),
                },
                "query": {
                    "type": "string",
                    "description": "What to play: song and artist, album, artist or playlist name.",
                },
                "kind": {
                    "type": "string",
                    "enum": list(_KINDS),
                    "description": (
                        "What query names. Default track. 'liked' = the user's Liked Songs "
                        "(query may be empty); 'my_playlist' = one of the user's own playlists "
                        "('minha playlist X'); 'playlist' prefers the user's own, then public."
                    ),
                },
            },
            "required": ["action"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        action = str(args.get("action") or "").strip()
        backend = get_pc_backend()
        if action == "now_playing":
            track = backend.now_playing()
            if track:
                return ToolExecutionResult(success=True, reply_text=f"Now playing on Spotify: {track}")
            return ToolExecutionResult(success=True, reply_text="Nothing is playing on Spotify right now.")
        if action in ("play", "search_spotify"):
            return self._play(args, context, backend)
        if action not in _MEDIA_ACTIONS:
            return _fail(f"Unknown media action '{action}'.")
        try:
            backend.media_key(action)
        except PcControlError as exc:
            return _fail(str(exc))
        context.user_print(f"🎵 Mídia: {action}")
        return ToolExecutionResult(success=True, reply_text=f"Media key sent: {action}.")


    def _play(self, args, context, backend) -> ToolExecutionResult:
        from ...utils.spotify_api import (
            SpotifyAuthError, SpotifyClient, SpotifyError, token_path,
        )

        query = str(args.get("query") or "").strip()
        kind = str(args.get("kind") or "track").strip().lower()
        if kind not in _KINDS:
            kind = "track"
        if not query and kind != "liked":
            try:
                backend.media_key("play_pause")
            except PcControlError as exc:
                return _fail(str(exc))
            return ToolExecutionResult(success=True, reply_text="Resumed playback.")
        client = SpotifyClient(getattr(context.cfg, "spotify_client_id", "") or "",
                               token_path(context.cfg))
        if not client.is_connected():
            context.user_print("🎵 Spotify não conectado: só abrindo a busca "
                               "(menu > Conectar Spotify para tocar direto)")
            backend.open_uri(f"spotify:search:{quote(query)}")
            return ToolExecutionResult(
                success=True,
                reply_text=(
                    f"Spotify is not connected, so only a search for '{query}' was opened. "
                    "To play songs directly, the user connects Spotify from the Jarvis menu "
                    "(right-click the top bar > Conectar Spotify)."
                ),
            )
        try:
            hit = client.play_query(query, kind, open_app=lambda: backend.open_uri("spotify:"))
        except SpotifyAuthError as exc:
            return _fail(f"{exc} Use the Jarvis menu: Conectar Spotify.")
        except SpotifyError as exc:
            return _fail(str(exc))
        except Exception as exc:  # network
            debug_log(f"spotify play failed: {type(exc).__name__}", "tools")
            return _fail("Could not reach Spotify. Check the internet connection.")
        from ...reply.quick_commands import count_song

        count_song(hit, context.cfg)
        context.user_print(f"🎵 Tocando: {hit.label}")
        return ToolExecutionResult(success=True, reply_text=f"Now playing on Spotify: {hit.label} ({hit.kind}).")


class OpenWebTool(Tool):
    @property
    def name(self) -> str:
        return "openWeb"

    @property
    def description(self) -> str:
        return (
            "Open something in the user's browser on this PC: a YouTube channel, a YouTube "
            "video, a YouTube or Google search, or a site (instagram, netflix, a domain). "
            "Use browser 'chrome' when the user mentions Chrome. Use this instead of "
            "webSearch whenever the user asks to OPEN or SHOW a page."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        from ...utils.web_open import KINDS

        return {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(KINDS)},
                "query": {"type": "string",
                          "description": "Channel name, video/search terms, or site name/domain."},
                "browser": {"type": "string", "enum": ["chrome", "edge", "firefox", "opera", "brave"],
                            "description": "Only when the user names a browser."},
            },
            "required": ["kind", "query"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        from ...utils.web_open import KINDS, open_target

        args = args or {}
        kind = str(args.get("kind") or "site")
        if kind not in KINDS:
            kind = "site"
        query = str(args.get("query") or "").strip()
        browser = str(args.get("browser") or "").strip() or None
        backend = get_pc_backend()
        ok, message = open_target(kind, query, browser, backend.open_url)
        if not ok:
            return _fail("Could not open the browser on this PC.")
        context.user_print(f"🌐 {message}")
        return ToolExecutionResult(success=True, reply_text=message)


class CloseWindowTool(Tool):
    @property
    def name(self) -> str:
        return "closeWindow"

    @property
    def description(self) -> str:
        return (
            "Close a browser tab on this PC (matched by words of the tab title, e.g. 'youtube', "
            "or the current tab when query is empty) or close a program (spotify, discord, "
            "chrome) the way clicking the X does."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["tab", "app"]},
                "query": {"type": "string", "description": "Tab title words or program name."},
                "browser": {"type": "string", "enum": ["chrome", "edge", "firefox", "opera", "brave"]},
            },
            "required": ["kind"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        kind = str(args.get("kind") or "tab")
        query = str(args.get("query") or "").strip()
        browser = str(args.get("browser") or "").strip() or None
        backend = get_pc_backend()
        try:
            if kind == "app":
                if not query:
                    return _fail("Say which program to close.")
                count = backend.close_app(query)
                if not count:
                    return ToolExecutionResult(success=True, reply_text=f"{query} is not open.")
                context.user_print(f"🗙 Fechando {query}")
                return ToolExecutionResult(success=True, reply_text=f"Asked {query} to close.")
            closed = backend.close_tab(query or None, browser)
        except PcControlError as exc:
            return _fail(str(exc))
        if not closed:
            return ToolExecutionResult(success=True, reply_text=f"No open tab matches '{query}'.")
        context.user_print(f"🗙 Aba fechada: {closed}")
        return ToolExecutionResult(success=True, reply_text=f"Closed the tab: {closed}")


class VolumeTool(Tool):
    @property
    def name(self) -> str:
        return "setVolume"

    @property
    def description(self) -> str:
        return (
            "Change the sound volume on this PC: the whole system, or only one program "
            "(e.g. 'lower Chrome', 'Spotify at 40', 'mute Discord'). Use level for an "
            "exact percentage, change for relative steps (+10, -20), mute to silence."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "app": {
                    "type": "string",
                    "description": "Program name (chrome, spotify, discord...). Omit for the whole system.",
                },
                "level": {"type": "number", "description": "Exact volume 0-100."},
                "change": {"type": "number", "description": "Relative change, e.g. 10 or -20."},
                "mute": {"type": "boolean", "description": "true to mute, false to unmute."},
            },
            "required": [],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        app = str(args.get("app") or "").strip() or None
        level = _number(args.get("level"))
        change = _number(args.get("change"))
        mute = args.get("mute") if isinstance(args.get("mute"), bool) else None
        if level is None and change is None and mute is None:
            return _fail("Say the volume level, how much to change it, or whether to mute.")
        try:
            result = get_pc_backend().set_volume(
                app,
                None if level is None else int(level),
                None if change is None else int(change),
                mute,
            )
        except PcControlError as exc:
            return _fail(str(exc))
        target = "System volume" if result.target == "master" else f"Volume of {result.target}"
        state = "muted" if result.muted else f"{result.level}%"
        context.user_print(f"🔊 {target}: {state}")
        return ToolExecutionResult(success=True, reply_text=f"{target} is now {state}.")


class WhatsAppTool(Tool):
    @property
    def name(self) -> str:
        return "sendWhatsApp"

    @property
    def description(self) -> str:
        return (
            "Prepare a WhatsApp message on this PC: opens WhatsApp with the chat and "
            "the text already written, ready for the user to press Enter. Contact is a "
            "saved name (mom, João) or a phone number."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "contact": {"type": "string", "description": "Saved contact name or phone number."},
                "message": {"type": "string", "description": "Exact text to send."},
            },
            "required": ["message"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        message = str(args.get("message") or "").strip()
        contact = str(args.get("contact") or "").strip()
        if not message:
            return _fail("Say what the message should say.")
        contacts = dict(getattr(context.cfg, "whatsapp_contacts", {}) or {})
        phone, label = resolve_whatsapp_contact(contact, contacts)
        backend = get_pc_backend()
        text = quote(message)
        app_uri = f"whatsapp://send?text={text}" + (f"&phone={phone}" if phone else "")
        opened = backend.open_uri(app_uri)
        if not opened:
            web = f"https://web.whatsapp.com/send?text={text}" + (f"&phone={phone}" if phone else "")
            opened = backend.open_uri(web)
        if not opened:
            return _fail("Could not open WhatsApp on this PC.")
        context.user_print(f"💬 WhatsApp pronto para {label or 'escolher o contato'}")
        if phone:
            return ToolExecutionResult(
                success=True,
                reply_text=f"WhatsApp opened with the message to {label} written. The user presses Enter to send.",
            )
        known = ", ".join(sorted(contacts)) or "none saved"
        return ToolExecutionResult(
            success=True,
            reply_text=(
                f"No saved number for '{contact}'. WhatsApp opened with the message written; "
                f"the user picks the contact. Saved contacts: {known}. Numbers are added in "
                "Settings > DXS > WhatsApp contacts."
            ),
        )


def resolve_whatsapp_contact(contact: str, contacts: Dict[str, str]) -> tuple[Optional[str], str]:
    """Return ``(digits, display_name)``; digits are None when unknown."""
    digits = "".join(ch for ch in contact if ch.isdigit())
    if len(digits) >= 8:
        return digits, contact
    if not contact or not contacts:
        return None, contact
    by_key = {normalise_name(name): (number, name) for name, number in contacts.items()}
    match = process.extractOne(normalise_name(contact), list(by_key), scorer=fuzz.WRatio)
    if match and match[1] >= 85:
        number, name = by_key[match[0]]
        return number, name
    return None, contact


class ReminderTool(Tool):
    @property
    def name(self) -> str:
        return "reminder"

    @property
    def description(self) -> str:
        return (
            "Create, list or cancel reminders. At the due time the PC shows an alert and "
            "plays a sound. Use minutes_from_now for 'in 10 minutes' or at for a clock "
            "time ('15:00') or date and time ('2026-12-20T09:00')."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["create", "list", "cancel"]},
                "text": {"type": "string", "description": "What to remind about (create) or which one (cancel)."},
                "minutes_from_now": {"type": "number"},
                "at": {"type": "string", "description": "Clock time HH:MM or local ISO date-time."},
            },
            "required": ["action"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        args = args or {}
        action = str(args.get("action") or "create").strip()
        store = ReminderStore(reminders_path(context.cfg))
        now = datetime.now()
        if action == "list":
            pending = store.pending()
            if not pending:
                return ToolExecutionResult(success=True, reply_text="No pending reminders.")
            lines = [f"- {r.due_dt:%d/%m %H:%M}: {r.text}" for r in pending]
            return ToolExecutionResult(success=True, reply_text="Pending reminders:\n" + "\n".join(lines))
        if action == "cancel":
            removed = store.cancel(str(args.get("text") or ""))
            if not removed:
                return _fail("No pending reminder matches that.")
            return ToolExecutionResult(
                success=True,
                reply_text="Cancelled: " + "; ".join(r.text for r in removed),
            )
        if action != "create":
            return _fail(f"Unknown reminder action '{action}'.")
        text = str(args.get("text") or "").strip()
        if not text:
            return _fail("Say what the reminder is about.")
        try:
            due = parse_due(now, _number(args.get("minutes_from_now")), args.get("at"))
        except ValueError as exc:
            return _fail(str(exc))
        reminder = store.add(text, due)
        debug_log(f"reminder created id={reminder.id}", "tools")
        when = f"{due:%H:%M}" if due.date() == now.date() else f"{due:%d/%m às %H:%M}"
        context.user_print(f"⏰ Lembrete para {when}: {text}")
        return ToolExecutionResult(success=True, reply_text=f"Reminder set for {when}: {text}")


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class TaskListTool(Tool):
    @property
    def name(self) -> str:
        return "taskList"

    @property
    def description(self) -> str:
        return (
            "The user's to-do list on this PC (shown in the DXS panel). Add a task, list "
            "the pending ones, mark one as done or remove one."
        )

    @property
    def inputSchema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["add", "list", "done", "remove"]},
                "text": {"type": "string", "description": "The task (add) or which one (done/remove)."},
            },
            "required": ["action"],
        }

    def run(self, args: Optional[Dict[str, Any]], context: ToolContext) -> ToolExecutionResult:
        from ...utils.dxs_stores import TaskStore, tasks_path

        args = args or {}
        action = str(args.get("action") or "list").strip()
        text = str(args.get("text") or "").strip()
        store = TaskStore(tasks_path(context.cfg))
        if action == "list":
            pending = store.pending()
            if not pending:
                return ToolExecutionResult(success=True, reply_text="No pending tasks.")
            return ToolExecutionResult(success=True, reply_text="Pending tasks:\n" + "\n".join(
                f"- {t.text}" for t in pending))
        if action == "add":
            task = store.add(text)
            if task is None:
                return _fail("Say what the task is.")
            context.user_print(f"✅ Tarefa adicionada: {task.text}")
            return ToolExecutionResult(success=True, reply_text=f"Task added: {task.text}")
        if action in ("done", "remove"):
            matches = [t for t in store.find(text) if action == "remove" or not t.done]
            if not matches:
                return _fail("No task matches that.")
            task = matches[0]
            if action == "done":
                store.set_done(task.id, True)
                return ToolExecutionResult(success=True, reply_text=f"Marked as done: {task.text}")
            store.remove(task.id)
            return ToolExecutionResult(success=True, reply_text=f"Removed: {task.text}")
        return _fail(f"Unknown task action '{action}'.")
