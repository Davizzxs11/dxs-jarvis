"""DXS edition: music commands answered on the PC, without the LLM.

"pausa", "próxima", "toca Matuê É Sal" and similar short commands are
recognised here (Brazilian Portuguese, plus a few English words) and run
straight away. They answer instantly, work when the hosted model's quota is
used up, and spend no tokens. Anything that is not clearly one of these
commands returns None and goes through the normal reply engine.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Callable, Optional
from urllib.parse import quote

from ..debug import debug_log

_WAKE = r"(?:ei|hey|oi|ok|e ai|eai)?\s*(?:jarvis|jarves|jarbas|jarvi)\b"
_POLITE = r"(?:por favor|pfv|pf|pra mim|para mim|ai|aí|agora|rapidinho)"


def normalise(text: str) -> str:
    """Lowercase, no accents, no punctuation, single spaces."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    plain = re.sub(r"[^\w\s]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def strip_addressing(text: str) -> str:
    """Remove the wake word and politeness around the command."""
    t = normalise(text)
    t = re.sub(rf"^{_WAKE}\s*", "", t)
    t = re.sub(rf"\s*\b{_WAKE}$", "", t)
    for _ in range(2):
        t = re.sub(rf"^{_POLITE}\s+", "", t)
        t = re.sub(rf"\s+{_POLITE}$", "", t)
    return t.strip()


_MUSIC = r"(?:a |o |essa |esse |esta |este )?(?:musica|som|spotify|faixa|playlist|video)?"

_PAUSE = re.compile(rf"^(?:pausa|pausar|pause|pausa ai|para|parar|pare|silencio)\s*{_MUSIC}$")
_RESUME = re.compile(
    rf"^(?:continua|continuar|continue|despausa|despausar|retoma|retomar|play|"
    rf"volta a tocar|solta o som|toca|tocar)\s*{_MUSIC}$"
)
_NEXT = re.compile(rf"^(?:proxima|proximo|pula|pular|passa|passar|avanca|avancar|next|skip)\s*{_MUSIC}$"
                   r"|^(?:proxima|outra) (?:musica|faixa)$")
_PREVIOUS = re.compile(
    rf"^(?:anterior|volta|voltar|previous)\s*{_MUSIC}(?: anterior)?$|^(?:musica|faixa) anterior$"
)
_NOW_PLAYING = re.compile(
    r"^(?:que|qual) (?:musica|som) (?:e essa|e esse|ta tocando|esta tocando|e)$|^o que (?:ta|esta) tocando$"
)
_PLAY = re.compile(
    r"^(?:toca|tocar|toque|coloca|colocar|coloque|bota|botar|bote|poe|por|ponha|play|escutar|ouvir)\s+(.+)$"
)
_GENERIC = {"musica", "uma musica", "alguma musica", "algo", "alguma coisa", "um som", "som",
            "a musica", "o som", "spotify", "o spotify"}
_LIKED = re.compile(
    r"^(?:as |a )?(?:minhas? )?(?:playlist (?:de |das |dos )?)?(?:minhas? )?"
    r"(?:musicas? curtidas|curtidas|musicas? que (?:eu )?curti|favoritas|liked songs)"
    r"(?: (?:do|no) spotify)?$"
)
_KIND_PREFIX = (
    (re.compile(r"^(?:a |uma )?(?:minha|minhas|meu) playlists? (?:de |do |da |chamada )?"), "my_playlist"),
    (re.compile(r"^(?:a |uma )?playlist (?:de |do |da )?"), "playlist"),
    (re.compile(r"^(?:o |um )?(?:album|disco) (?:de |do |da )?"), "album"),
    (re.compile(r"^(?:o |a )?(?:artista|cantor|cantora|banda) "), "artist"),
    (re.compile(r"^(?:a |uma )?(?:musica|cancao|faixa) (?:de |do |da )?"), "track"),
)


_OPEN = r"(?:abre|abra|abrir|entra|entre|entrar|vai|va|acessa|acesse|mostra|mostre|me mostra|me abre)"
_SEARCH = r"(?:pesquisa|pesquise|pesquisar|procura|procure|procurar|busca|busque|buscar)"
_PLAYV = r"(?:toca|tocar|toque|coloca|coloque|bota|bote|poe|ponha|play|assiste|assistir|ver)"
_YT = r"(?:\s+(?:no|do|pelo|na)\s+(?:you ?tu?be?|yo ?tu?be?|youtub|yt))"
_BROWSER_SUFFIX = re.compile(
    r"\s+(?:no|do|pelo|com o|usando o|usando)\s+(?:meu\s+)?"
    r"(google chrome|chrome|edge|microsoft edge|firefox|opera gx|opera|brave|navegador)$"
)
_WEB_PATTERNS = (
    (re.compile(rf"^{_OPEN}\s+(?:(?:no|o|a|um)\s+)?canal\s+(?:do |da |de |dos |das )?(?P<q>.+?){_YT}?$"),
     "youtube_channel"),
    (re.compile(rf"^(?:{_OPEN}|{_PLAYV})\s+(?:o |um |a |uma )?(?:video|clipe)\s+(?:do |da |de )?(?P<q>.+?){_YT}?$"),
     "youtube_video"),
    (re.compile(rf"^{_PLAYV}\s+(?P<q>.+?){_YT}$"), "youtube_video"),
    (re.compile(rf"^{_SEARCH}\s+(?:por\s+)?(?P<q>.+?){_YT}$"), "youtube_search"),
    (re.compile(rf"^{_SEARCH}\s+(?:por\s+)?(?P<q>.+?)\s+(?:no|pelo) google$"), "web_search"),
    (re.compile(rf"^{_OPEN}\s+(?:o |a )?(?P<q>you ?tu?be?|yo ?tu?be?)$"), "youtube_home"),
    (re.compile(rf"^{_OPEN}\s+(?P<q>.+)$"), "site"),
)


_CLOSE = r"(?:fecha|feche|fechar|fecho|encerra|encerre)"
_CLOSE_TAB = re.compile(
    rf"^{_CLOSE}\s+(?:essa |esta |a |uma )?(?:aba|guia)(?:\s+(?:do|da|de|dos|das|que tem|com|com o|com a)\s+(?P<q>.+?))?$"
)
_CLOSE_THING = re.compile(rf"^{_CLOSE}\s+(?:o |a |os |as )?(?P<q>.+)$")


def parse_close(text: str) -> Optional[tuple]:
    """Return ``("tab"|"app", query, browser)`` for close requests, else None."""
    from ..utils.web_open import APP_URIS, SITES
    from ..utils.windows_pc import APP_ALIASES, BROWSER_ALIASES

    t = strip_addressing(text)
    if not t or len(t) > 100 or not re.match(rf"^{_CLOSE}\b", t):
        return None
    browser = None
    m = _BROWSER_SUFFIX.search(t)
    if m:
        name = m.group(1)
        browser = None if name == "navegador" else name.replace("google ", "").replace("microsoft ", "")
        t = t[: m.start()].strip()
    tab = _CLOSE_TAB.match(t)
    if tab:
        return ("tab", (tab.group("q") or "").strip(), browser)
    thing = _CLOSE_THING.match(t)
    if not thing:
        return None
    name = thing.group("q").strip()
    if re.fullmatch(r"you ?tu?be?|yo ?tu?be?", name):
        return ("tab", "youtube", browser)  # a site, even though volume maps it to the browser
    if name in APP_URIS or name in BROWSER_ALIASES:
        return ("app", name, None)
    if name in SITES:
        return ("tab", name, browser)
    if name in APP_ALIASES:
        return ("app", name, None)
    return None


def parse_web(text: str) -> Optional[tuple]:
    """Return ``(kind, query, browser)`` for open/search requests, else None."""
    from ..utils.web_open import site_url

    t = strip_addressing(text)
    if not t or len(t) > 120:
        return None
    browser = None
    m = _BROWSER_SUFFIX.search(t)
    if m:
        name = m.group(1)
        browser = None if name == "navegador" else name.replace("google ", "").replace("microsoft ", "")
        t = t[: m.start()].strip()
    for pattern, kind in _WEB_PATTERNS:
        match = pattern.match(t)
        if not match:
            continue
        query = match.group("q").strip()
        if kind == "youtube_home":
            return ("site", "youtube", browser)
        if kind == "site":
            query = re.sub(r"^(?:o|a|os|as) ", "", query)
            if site_url(query) is None:
                domain = re.search(r"\b((?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?)(?![\w.-])", (text or "").lower())
                if domain is None:
                    return None  # not a site we know: let the assistant handle it
                query = domain.group(1)
            return ("site", query, browser)
        if query:
            return (kind, query, browser)
    return None


def parse_command(text: str) -> Optional[tuple]:
    """Return ``(action, query, kind)`` or None when it is not a music command."""
    t = strip_addressing(text)
    if not t or len(t) > 90:
        return None
    if _NOW_PLAYING.match(t):
        return ("now_playing", "", "")
    if _PAUSE.match(t):
        return ("pause", "", "")
    if _NEXT.match(t):
        return ("next", "", "")
    if _PREVIOUS.match(t):
        return ("previous", "", "")
    if _RESUME.match(t):
        return ("resume", "", "")
    m = _PLAY.match(t)
    if not m:
        return None
    rest = re.sub(r"\s+(?:no|do|pelo) spotify$", "", m.group(1)).strip()
    if rest in _GENERIC:
        return ("resume", "", "")
    if _LIKED.match(rest):
        return ("play", "", "liked")
    kind = "track"
    for pattern, name in _KIND_PREFIX:
        if pattern.match(rest):
            kind = name
            rest = pattern.sub("", rest, count=1).strip()
            break
    if not rest:
        return ("resume", "", "")
    if kind == "my_playlist" and _LIKED.match(rest):
        return ("play", "", "liked")
    return ("play", original_words(text, rest), kind)


def original_words(text: str, normalised_tail: str) -> str:
    """The user's own spelling (accents kept) for the last words of ``text``.

    ``normalised_tail`` is the accent-free query; the same number of words is
    taken from the end of the original text, minus a trailing "no Spotify".
    """
    words = re.findall(r"[\w'&]+", text or "")
    plain = [normalise(w) for w in words]
    while plain:
        last_two = " ".join(plain[-2:])
        if len(plain) >= 2 and (re.fullmatch(_POLITE, last_two)
                                or re.fullmatch(r"(?:no|do|pelo) spotify", last_two)):
            words, plain = words[:-2], plain[:-2]
        elif re.fullmatch(_POLITE, plain[-1]):
            words, plain = words[:-1], plain[:-1]
        else:
            break
    count = len(normalised_tail.split())
    tail = words[-count:] if count else []
    if [normalise(w) for w in tail] != normalised_tail.split():
        return normalised_tail
    return " ".join(tail)


_SPOTIFY_LINK = re.compile(r"(?:https?://open\.spotify\.com/(?:intl-[a-z-]+/)?|spotify:)(track|album|playlist|artist)[/:]([A-Za-z0-9]{10,40})\S*")


def parse_spotify_link(text: str) -> Optional[str]:
    """The ``spotify:`` address of a link sent on its own or with a few words around it."""
    found = _SPOTIFY_LINK.search(text or "")
    if not found or len(_SPOTIFY_LINK.sub(" ", text).split()) > 7:
        return None
    return f"spotify:{found.group(1)}:{found.group(2)}"


def _watching(backend) -> bool:
    """A video plays and Spotify does not, so "pausa" means the video."""
    try:
        reader = backend.video()
        video = reader.now() if reader is not None else None
        return bool(video and video.playing and not backend.now_playing())
    except Exception as exc:
        debug_log(f"video not read ({type(exc).__name__})", "reply")
        return False


def count_song(hit, cfg) -> None:
    """One more song for the trophies and the monthly look back."""
    from ..dxs import count

    count("musicas", name=hit.subtitle.split(",")[0].strip() if hit.kind == "track" else "", cfg=cfg)


def try_quick_command(text: str, cfg, *, backend=None,
                      client_factory: Optional[Callable] = None, in_routine: bool = False) -> Optional[str]:
    """Run a recognised command; returns the reply, or None to use the LLM.

    A step of a routine never starts another routine.
    """
    from .quick_life import parse_life, run_life

    request = parse_life(text)
    if request is not None:
        from ..dxs import save_choice, tell_island
        from ..utils.windows_pc import get_pc_backend

        return run_life(request, cfg, backend or get_pc_backend(), tell_island, save_choice)
    from .quick_world import parse_world, run_world

    world = parse_world(text)
    if world is not None:
        from ..dxs import save_choice, tell_island
        from ..utils.windows_pc import get_pc_backend

        return run_world(world, cfg, backend or get_pc_backend(), tell_island, save_choice)
    from .quick_tools import parse_tool, run_tool

    tool = parse_tool(text)
    if tool is not None and not (tool[0] == "routine" and in_routine):
        from ..dxs import save_choice, tell_island

        return run_tool(tool, tell_island, save_choice, lambda step: try_quick_command(
            step, cfg, backend=backend, client_factory=client_factory, in_routine=True))
    close = parse_close(text)
    if close is not None:
        from ..utils.windows_pc import PcControlError, get_pc_backend

        what, query, browser = close
        debug_log(f"quick close command: {what}", "reply")
        pc = backend or get_pc_backend()
        try:
            if what == "app":
                count = pc.close_app(query)
                return (f"Fechei o {query.title()}." if count
                        else f"O {query.title()} não está aberto.")
            closed = pc.close_tab(query or None, browser)
        except PcControlError as exc:
            return str(exc)
        if closed:
            return f"Fechei a aba “{closed.rsplit(' - ', 1)[0]}”."
        return f"Não achei nenhuma aba de {query} aberta." if query else "Não achei aba pra fechar."
    link = parse_spotify_link(text)
    web = parse_web(text) if link is None else None
    if web is not None:
        from ..utils.web_open import open_target
        from ..utils.windows_pc import get_pc_backend

        kind, query, browser = web
        debug_log(f"quick web command: {kind}", "reply")
        pc = backend or get_pc_backend()
        ok, message = open_target(kind, query, browser, pc.open_url)
        return message if ok else "Não consegui abrir o navegador."
    parsed = ("play", link, "link") if link else parse_command(text)
    if parsed is None:
        return None
    action, query, kind = parsed
    debug_log(f"quick command: {action}", "reply")

    from ..utils.spotify_api import SpotifyAuthError, SpotifyClient, SpotifyError, token_path
    from ..utils.windows_pc import PcControlError, get_pc_backend

    backend = backend or get_pc_backend()
    if action == "pause" and _watching(backend):
        from .quick_life import run_video

        return run_video("pause", 0, backend)
    if client_factory is None:
        client_factory = lambda: SpotifyClient(  # noqa: E731
            getattr(cfg, "spotify_client_id", "") or "", token_path(cfg))
    client = client_factory()
    connected = client.is_connected()

    def media_key(key: str, done: str) -> str:
        try:
            backend.media_key(key)
        except PcControlError as exc:
            return str(exc)
        return done

    try:
        if action == "now_playing":
            track = backend.now_playing()
            return f"Tocando agora: {track}." if track else "Nada tocando no Spotify agora."
        if action == "next":
            return media_key("next", "Próxima.")
        if action == "previous":
            return media_key("previous", "Voltando a anterior.")
        if action == "pause":
            if connected:
                client.pause()
                return "Pausado."
            return media_key("play_pause", "Pausado.")
        if action == "resume":
            if connected:
                client.resume()
                return "Voltando a tocar."
            return media_key("play_pause", "Voltando a tocar.")
        # play
        if not connected:
            if kind == "liked":
                return ("Pra tocar suas curtidas, conecte o Spotify: "
                        "botão direito na barra > Conectar Spotify.")
            if kind == "link":
                backend.open_uri(query)
                return "Abri no Spotify. Pra eu dar play direto, conecte o Spotify nas Configurações."
            backend.open_uri(f"spotify:search:{quote(query)}")
            return ("Abri a busca no Spotify. Pra eu tocar direto, conecte o Spotify: "
                    "botão direito na barra > Conectar Spotify.")
        hit = client.play_query(query, kind, open_app=lambda: backend.open_uri("spotify:"))
        print(f"  🎵 Tocando: {hit.label}", flush=True)
        count_song(hit, cfg)
        return f"Tocando {hit.label}."
    except SpotifyAuthError as exc:
        return f"{exc} Botão direito na barra > Conectar Spotify."
    except SpotifyError as exc:
        if str(exc) == "NO_DEVICE":
            if action in ("pause", "resume"):
                return media_key("play_pause", "Pausado." if action == "pause" else "Voltando a tocar.")
            return "O Spotify não achou onde tocar. Abra o app e peça de novo."
        return str(exc)
    except Exception as exc:  # network
        debug_log(f"quick command failed: {type(exc).__name__}", "reply")
        return "Não consegui falar com o Spotify agora. Confira a internet."
