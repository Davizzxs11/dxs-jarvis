"""DXS edition: requests about the video, the live, matches, Steam and the phone, without the LLM.

Parsed here in Brazilian Portuguese like the other quick requests. OBS and the
store are asked from here; what needs a click or a drawing goes to the island.
"""

from __future__ import annotations

import re
from typing import Callable, Optional, Tuple

from ..debug import debug_log
from .quick_commands import strip_addressing

Request = Tuple[str, object]

_PC = r"(?:o\s+|esse\s+|meu\s+)?(?:pc|computador)"
_THIS_VIDEO = r"(?:o\s+|esse\s+|este\s+|a\s+|essa\s+)?(?:video|filme|episodio|live)"
_AFTER_VIDEO = re.compile(rf"(?:desliga|desligue|desligar)\s+{_PC}\s+(?:quando|assim que|depois que|no fim d[eo]?)\s+(?:{_THIS_VIDEO}|terminar|acabar)(?:\s+(?:acabar|terminar|o\s+video))?"
                          rf"|quando\s+{_THIS_VIDEO}\s+(?:acabar|terminar)\s+(?:desliga|desligue)\s+{_PC}")
_POWER_OFF = re.compile(rf"(?:desliga|desligue|desligar)\s+{_PC}(?:\s+(?:em|daqui a)\s+(?P<minutes>\d{{1,3}})\s*(?:min|minutos?))?")
_POWER_STAY = re.compile(rf"(?:cancela|cancele)\s+(?:o\s+)?(?:desligamento|desligar)|(?:nao|n)\s+(?:desliga|desligue)(?:\s+(?:mais|{_PC}))*|deixa\s+{_PC}\s+ligado")
_MOMENT = re.compile(rf"(?:marca|marque|guarda|guarde|salva|salve|anota|anote)\s+(?:esse|este|o|esse aqui)\s+(?:momento|minuto|trecho|ponto)(?:\s+(?:do|desse)\s+{_THIS_VIDEO})?(?:\s+(?P<why>.+))?")
_MOMENTS = re.compile(r"(?:me\s+)?(?:mostra|mostre|abre|quais|cade|lista)?\s*(?:os\s+)?(?:meus\s+)?momentos(?:\s+(?:marcados|salvos|dos videos))?")
_SUMMARY = re.compile(rf"(?:me\s+)?(?:resume|resuma|resumo\s+d[eo]|faz\s+(?:um\s+)?resumo\s+d[eo]?)\s+(?:{_THIS_VIDEO}|isso)(?:\s+(?:pra|para)\s+mim)?|do\s+que\s+(?:fala|se\s+trata)\s+{_THIS_VIDEO}")
_WATCH = re.compile(r"(?:me\s+)?(?:avisa|avise)\s+quando\s+(?:o\s+|a\s+)?(?P<name>.+?)\s+(?:baixar(?:\s+(?:de\s+)?preco)?|ficar\s+(?:barato|mais\s+barato|em\s+promocao)|entrar\s+em\s+promocao|tiver\s+(?:em\s+)?promocao)(?:\s+na\s+steam)?"
                    r"|(?:vigia|vigie)\s+(?:o\s+)?(?:preco\s+d[eoa]\s+)?(?:jogo\s+)?(?P<name2>.+?)(?:\s+na\s+steam)?")
_UNWATCH = re.compile(r"(?:para|pare)\s+de\s+(?:vigiar|olhar)\s+(?:o\s+)?(?:preco\s+d[eoa]\s+)?(?:jogo\s+)?(?P<name>.+?)(?:\s+na\s+steam)?")
_WATCHED = re.compile(r"(?:me\s+)?(?:mostra|quais|lista)?\s*(?:os\s+|meus\s+)*jogos\s+(?:vigiados|que\s+(?:voce|vc)\s+(?:ta\s+)?vigia(?:ndo)?)|minha\s+lista\s+(?:da|de)\s+(?:steam|promocao|promocoes)")
_PRICE = re.compile(r"(?:quanto\s+(?:ta|esta|custa|e)|qual\s+(?:e\s+)?o\s+preco\s+d[eoa])\s+(?:o\s+|a\s+)?(?:jogo\s+)?(?P<name>.+?)\s+na\s+steam")
_SCORE = re.compile(r"(?:qual\s+(?:e\s+)?o\s+)?placar(?:\s+(?:do\s+jogo|do\s+(?P<team>[a-z ]{3,30})))?|quanto\s+(?:ta|esta)\s+o\s+jogo(?:\s+do\s+(?P<team2>[a-z ]{3,30}))?|(?:como|quanto)\s+(?:ta|esta)\s+(?:o\s+)?jogo\s+do\s+(?P<team3>[a-z ]{3,30})")
_TEAM = re.compile(r"(?:o\s+)?meu\s+time\s+(?:e|do\s+coracao\s+e)\s+(?:o\s+|a\s+)?(?P<team>.{3,30})")
_CHANNEL = re.compile(r"(?:o\s+)?meu\s+canal\s+(?:da|do|na|no)\s+(?P<place>kick|twitch|youtube)\s+(?:e|é)\s+(?:o\s+)?(?P<name>\S+)", re.IGNORECASE)
_SCENE = re.compile(r"(?:(?:vai|va|muda|mude|troca|troque|passa|passe|bota|coloca|volta)\s+(?:pra|para|a|na|pro)\s+)(?:a\s+)?(?:cena|tela)\s+(?:de\s+|do\s+|da\s+)?(?P<name>.+)|cena\s+(?:de\s+|do\s+|da\s+)?(?P<name2>.+)")
_LIVE = (("live_on", re.compile(r"(?:comeca|comece|inicia|inicie|abre|abra|liga|ligue)\s+(?:a\s+)?(?:minha\s+)?(?:live|transmissao|stream)")),
         ("live_off", re.compile(r"(?:encerra|encerre|termina|termine|finaliza|para|pare|fecha|desliga)\s+(?:a\s+)?(?:minha\s+)?(?:live|transmissao|stream)")),
         ("live_how", re.compile(r"(?:como\s+(?:ta|esta)\s+(?:a\s+)?(?:minha\s+)?(?:live|transmissao)|quanto\s+tempo\s+(?:de|to\s+em)\s+live|status\s+da\s+live)")),
         ("record", re.compile(r"(?:comeca|comece|inicia|inicie)\s+(?:a\s+)?(?:gravar|gravacao)(?:\s+(?:a\s+tela|no\s+obs))?|grava\s+a\s+tela")),
         ("record_off", re.compile(r"(?:para|pare|termina|encerra)\s+(?:de\s+gravar|a\s+gravacao)")),
         ("clip", re.compile(r"(?:clipa|clipe|clipar)(?:\s+(?:isso|essa|ai))*|(?:salva|salve|faz|faca)\s+(?:o\s+|um\s+|esse\s+)?clipe(?:\s+(?:disso|ai))?")),
         ("mic_off", re.compile(r"(?:muta|mute|mutar|fecha|desliga)\s+(?:o\s+|meu\s+)*(?:mic|microfone)(?:\s+(?:da\s+live|no\s+obs))?")),
         ("mic_on", re.compile(r"(?:desmuta|desmute|desmutar|abre|liga)\s+(?:o\s+|meu\s+)*(?:mic|microfone)(?:\s+(?:da\s+live|no\s+obs))?")),
         ("chat_on", re.compile(r"(?:mostra|mostre|abre|abra|liga|cade)\s+(?:o\s+)?chat(?:\s+(?:da\s+live|da\s+kick|da\s+twitch|do\s+youtube))?")),
         ("chat_off", re.compile(r"(?:esconde|esconda|fecha|feche|tira|desliga)\s+(?:o\s+)?chat(?:\s+da\s+live)?")),
         ("phone", re.compile(r"(?:liga|conecta|conecte|ligue|configura)\s+(?:o\s+|meu\s+)*(?:celular|telegram|telefone)")),
         ("alerts", re.compile(r"(?:liga|ligue|conecta|conecte|configura)\s+(?:os\s+)?(?:alertas?(?:\s+da\s+live)?|o\s+streamelements|streamelements)")),
         ("fps_on", re.compile(r"(?:mostra|mostre|liga|quero\s+ver|coloca)\s+(?:o\s+|os\s+)?(?:fps|quadros)(?:\s+(?:na\s+ilha|do\s+jogo|no\s+jogo))?")),
         ("fps_off", re.compile(r"(?:esconde|esconda|tira|desliga)\s+(?:o\s+|os\s+)?(?:fps|quadros)(?:\s+(?:na\s+ilha|do\s+jogo|da\s+ilha))?")))


def parse_world(text: str) -> Optional[Request]:
    """``(what, detail)`` for one of these requests, else None."""
    t = strip_addressing(text)
    if not t or len(t) > 160:
        return None
    channel = _CHANNEL.search(text)
    if channel:
        return ("channel", (channel.group("place").lower(), channel.group("name").strip(" .,!?@")))
    if _AFTER_VIDEO.fullmatch(t):
        return ("after_video", None)
    if _POWER_STAY.fullmatch(t):
        return ("power", -1)
    found = _POWER_OFF.fullmatch(t)
    if found:
        return ("power", int(found.group("minutes") or 0))
    found = _MOMENT.fullmatch(t)
    if found:
        return ("moment", found.group("why") or "")
    if _MOMENTS.fullmatch(t) and "momentos" in t and t != "momentos":
        return ("moments", None)
    if _SUMMARY.fullmatch(t):
        return ("summary", None)
    for what, pattern in _LIVE:
        if pattern.fullmatch(t):
            return (what, None)
    for what, pattern in (("watched", _WATCHED), ("unwatch", _UNWATCH), ("price", _PRICE), ("watch", _WATCH), ("score", _SCORE), ("team", _TEAM), ("obs_scene", _SCENE)):
        found = pattern.fullmatch(t)
        if found:
            return (what, next((value.strip() for value in found.groupdict().values() if value), ""))
    return None


def _obs(what: str, detail: str) -> str:
    from ..utils.obs_client import Obs, ObsError
    from ..utils.video_extras import clock

    try:
        with Obs() as obs:
            if what == "obs_scene":
                return f"Cena {obs.go_to(detail)}."
            if what == "record":
                obs.ask("StartRecord")
                return "Gravando."
            if what == "record_off":
                return "Parei de gravar. " + ("O vídeo está em " + str(obs.ask("StopRecord").get("outputPath") or "sua pasta de gravações")) + "."
            if what == "clip":
                path = obs.clip()
                return "Clipe salvo." + (f" Ficou em {path}." if path else "")
            if what in ("mic_on", "mic_off"):
                known = obs.microphone(what == "mic_off")
                return ("Microfone fechado na live." if what == "mic_off" else "Microfone aberto na live.") if known else "Não achei microfone no OBS."
            now = obs.status()
            if not now["live"]:
                return "Você não está ao vivo agora." + (" Mas está gravando." if now["recording"] else "")
            return f"Ao vivo há {clock(now['live_ms'])}." + (f" Perdendo {now['skipped']}% dos quadros, a internet está oscilando.".replace(".", ",", 1) if now["skipped"] >= 2 else " Tudo certo.")
    except ObsError as exc:
        return str(exc)


def _steam(what: str, name: str) -> str:
    from ..utils.steam_watch import SteamList, money, search

    games = SteamList()
    if what == "unwatch":
        gone = games.remove(name)
        return f"Parei de vigiar o {gone}." if gone else "Esse eu não estava vigiando."
    if what == "watched":
        known = games.all()
        return "Tô de olho em: " + ", ".join(f"{g.name} ({money(g.price)})" for g in known) + "." if known else "Nenhum ainda. Fala: me avisa quando tal jogo baixar."
    try:
        offer = search(name)
    except Exception as exc:
        debug_log(f"steam not reached ({type(exc).__name__})", "reply")
        return "A Steam não respondeu agora."
    if offer is None:
        return "Não achei esse jogo à venda na Steam."
    now = f"{offer.name} está {money(offer.price) if offer.price <= 0 else 'por ' + money(offer.price)}" + (f", com {offer.discount}% de desconto" if offer.discount else "")
    if what == "price":
        return now + "."
    games.add(offer)
    return f"Tô de olho. {now}. Te aviso quando baixar."


def _score(team: str) -> str:
    from ..utils.live_score import line, today

    if not team:
        return "Me fala o seu time primeiro. Tipo: meu time é o Corinthians."
    try:
        games = today(team)
    except Exception as exc:
        debug_log(f"scores not reached ({type(exc).__name__})", "reply")
        return "Não consegui ver os jogos agora."
    if not games:
        return f"Não achei jogo do {team.title()} hoje."
    return ". ".join(line(game) + {"in": ", ao vivo", "post": ", encerrado"}.get(game["state"], "") for game in games) + "."


def _moment(why: str, pc) -> str:
    from ..utils.dxs_stores import NoteStore
    from ..utils.video_extras import clock

    reader = pc.video()
    try:
        video = reader.now() if reader is not None else None
    except Exception:
        video = None
    if video is None:
        return "Não achei nenhum vídeo tocando pra marcar."
    at = clock(video.position_ms)
    NoteStore().add(f"{video.title}\n{video.channel}\nem {at}" + (f"\n{why}" if why else ""), "momento")
    return f"Marquei em {at}. Fala “meus momentos” pra ver."


def run_world(request: Request, cfg, pc, tell: Callable[..., None], save: Callable[[dict], object]) -> str:
    """Do it and say what was done."""
    what, detail = request
    debug_log(f"world request: {what}", "reply")
    if what in ("obs_scene", "record", "record_off", "clip", "mic_on", "mic_off", "live_how"):
        return _obs(what, str(detail or ""))
    if what in ("watch", "unwatch", "watched", "price"):
        return _steam(what, str(detail or ""))
    if what == "score":
        from ..config import load_settings

        return _score(str(detail or "") or load_settings().dxs_team)
    if what == "moment":
        return _moment(str(detail), pc)
    if what == "power":
        if detail < 0:
            tell("power", seconds=-1)
            pc.cancel_power_off()
            return "Fechado, o PC fica ligado."
        seconds = max(60, detail * 60)
        if not pc.power_off(seconds):
            return "Não consegui desligar por aqui."
        tell("power", seconds=seconds)
        return f"Desligo em {detail or 1} minuto{'s' if detail > 1 else ''}. Se mudar de ideia, fala “cancela o desligamento”."
    if what in ("team", "channel"):
        values = {"dxs_team": str(detail).title()} if what == "team" else {f"dxs_{detail[0]}": detail[1]}
        save(values)
        tell("choices")
        return f"Anotado, {str(detail).title()}. Te aviso dos gols." if what == "team" else f"Guardei seu canal da {detail[0].title()}. Fala “mostra o chat” quando estiver ao vivo."
    if what in ("fps_on", "fps_off"):
        save({"dxs_fps": what == "fps_on"})
        tell("choices")
        return "FPS na ilha durante o jogo. Precisa do MSI Afterburner aberto com o RivaTuner." if what == "fps_on" else "Tirei o FPS."
    if what == "moments":
        from ..utils.dxs_stores import NoteStore

        found = NoteStore().all("momento")
        if not found:
            return "Você ainda não marcou nenhum. Durante um vídeo, fala “marca esse momento”."
        tell("moments", ids=[note.id for note in found[:30]])
        return f"Você tem {len(found)}, estão na ilha."
    tell(what)
    return {"after_video": "Fechado, desligo quando esse vídeo acabar.", "summary": "Vou ver a legenda do vídeo.", "live_on": "Confirma na ilha pra entrar ao vivo.",
            "live_off": "Confirma na ilha pra encerrar.", "phone": "Vamos lá, segue os passos na ilha.", "alerts": "Vamos lá, segue os passos na ilha.", "chat_on": "Abrindo o chat.", "chat_off": "Escondi o chat."}[what]
