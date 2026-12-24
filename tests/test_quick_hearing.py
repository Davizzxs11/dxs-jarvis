"""From being called to answering: nothing waits without a reason, and nothing said is lost."""

from __future__ import annotations

import json
import queue
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from jarvis.activity import JarvisState, get_jarvis_state
from jarvis.dxs import DXS_ISLAND_PREFIX, DXS_SEED_CONFIG, seed_dxs_config
from jarvis.listening import listener as listener_module
from jarvis.listening.listener import _TranscriptionJob, _TranscriptionResult
from jarvis.listening.state_manager import CONTINUATION_SECONDS, MOST_CONTINUATION_SECONDS, StateManager
from jarvis.listening.wake_detection import is_called_by_name, is_stop_command, pause_after
from jarvis.utils.voice_timings import VoiceTimings
from tests.test_hot_window_input import _create_listener

pytestmark = pytest.mark.unit
ALIASES = ["járvis", "jar is", "javis"]


@pytest.mark.parametrize("text, called", [
    ("Jarvis, que horas são?", True), ("Ei Jarvis, toca Matuê", True), ("fala Jarvis", True), ("pausa a música, Jarvis", True), ("Járvis abre o Discord", True), ("jar is abre o Discord", True),
    ("eu falei com o Jarvis ontem", False), ("esse tal de Jarvis é bom demais", False), ("que horas são", False), ("", False)])
def test_calling_someone_is_told_from_talking_about_him(text, called):
    assert is_called_by_name(text, "jarvis", ALIASES) is called


@pytest.mark.parametrize("text, pause", [("Jarvis", None), ("Ei, Jarvis!", None), ("Jarvis, que horas são?", 0.0), ("Jarvis pausa", 0.0), ("pausa, Jarvis", 1.2), ("que horas são", 0.0)])
def test_only_a_bare_call_waits_for_the_request(text, pause):
    assert pause_after(text, "jarvis", ALIASES) == pause


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("jarvis.listening.state_manager.time.time", lambda: now[0])
    return now


def test_a_complete_request_goes_at_once_and_waits_only_for_speech_going_on(clock):
    state = StateManager(voice_collect_seconds=4.5)
    state.start_collection("jarvis que horas são", language="pt", pause=0.0)
    assert state.check_collection_timeout()
    assert not state.check_collection_timeout(speaking=True)
    clock[0] += CONTINUATION_SECONDS + 0.1
    assert state.check_collection_timeout(speaking=True)


def test_a_noisy_room_cannot_hold_a_request_for_long(clock):
    state = StateManager(voice_collect_seconds=4.5)
    state.start_collection("jarvis que horas são", language="pt", pause=0.0)
    waited = 0.0
    while not state.check_collection_timeout(speaking=True):
        clock[0] += 1.0
        waited += 1.0
        state.add_to_collection("barulho", language="pt", pause=0.0)
        assert waited <= MOST_CONTINUATION_SECONDS + 1


def test_after_a_bare_call_there_is_time_to_speak(clock):
    state = StateManager(voice_collect_seconds=4.5)
    state.start_collection("jarvis", language="pt")
    clock[0] += 4.0
    assert not state.check_collection_timeout()
    state.add_to_collection("que horas são", language="pt", pause=0.0)
    assert state.check_collection_timeout() and state.get_pending_query() == "jarvis que horas são"


# ── the listener ────────────────────────────────────────────────────────
@pytest.fixture
def ear(monkeypatch):
    made = _create_listener()
    listener = made[0] if isinstance(made, tuple) else made
    listener.tts.is_speaking.return_value = False
    listener._whisper_backend = "faster-whisper"
    listener._timings = MagicMock()
    listener._intent_judge = MagicMock(available=True)
    listener.sent = []
    monkeypatch.setattr(listener, "_dispatch_query", lambda query, **_: listener.sent.append(query))
    get_jarvis_state().set_state(JarvisState.IDLE)
    yield listener
    listener._stop_thinking_tune()
    get_jarvis_state().set_state(JarvisState.IDLE)


def says(ear, text):
    now = time.time()
    ear._process_transcript(text, 0.1, now - 1.5, now - 0.5, language="pt", generation=ear._capture_generation, captured_during_tts=False,
                            captured_tts_start_time=ear.echo_detector._tts_start_time)
    ear._check_query_timeout()


def test_a_called_request_is_sent_at_once_without_asking_anyone(ear):
    says(ear, "Jarvis, que horas são?")
    assert ear.sent == ["Jarvis, que horas são?"]
    ear._intent_judge.judge.assert_not_called()


def test_the_name_alone_waits_and_joins_what_comes_next(ear):
    says(ear, "Jarvis")
    assert ear.sent == [] and ear.state_manager.is_collecting()
    says(ear, "abre o Discord")
    assert ear.sent == ["Jarvis abre o Discord"]


def test_talking_about_him_still_goes_to_the_judge(ear):
    ear._intent_judge.judge.return_value = SimpleNamespace(directed=False, stop=False, confidence="high", reasoning="", query="")
    says(ear, "ontem eu mostrei o Jarvis pra galera")
    ear._intent_judge.judge.assert_called_once()
    assert ear.sent == []


def test_what_is_being_said_when_the_call_is_accepted_is_kept(ear):
    ear.is_speech_active = True
    ear._utterance_frames = [np.ones(320, dtype=np.float32)] * 5
    says(ear, "Jarvis")
    assert ear.is_speech_active and len(ear._utterance_frames) == 5


def probe(ear, text):
    now = time.time()
    return _TranscriptionResult(text, "pt", (), now, now, 0.0, ear._capture_generation, False, 0.0, probe=True)


def test_the_island_answers_the_name_before_the_sentence_ends(ear):
    ear.is_speech_active = True
    ear._handle_transcription_result(probe(ear, "jarvis que"))
    assert get_jarvis_state().state is JarvisState.LISTENING and ear.sent == []
    ear._lit_since -= 2
    ear._check_query_timeout()
    assert get_jarvis_state().state is JarvisState.LISTENING      # still talking
    ear.is_speech_active = False
    ear._check_query_timeout()                                    # and it led nowhere
    assert get_jarvis_state().state is JarvisState.IDLE


def job(ear, text, is_probe=False):
    return _TranscriptionJob(np.zeros(16000, dtype=np.float32), 1.0, 2.0, 0.1, ear._capture_generation, False, 0.0, probe=is_probe)


@pytest.mark.parametrize("text, told", [("jarvis que", 1), ("então eu", 0)])
def test_the_beginning_of_a_sentence_matters_only_with_the_name(ear, text, told):
    ear._transcribe_audio = lambda audio: (text, "pt", ())
    ear._transcription_jobs_q.put(job(ear, text, True))
    ear._transcription_jobs_q.put(None)
    ear._run_transcription_worker()
    assert ear._transcription_results_q.qsize() == told
    ear._timings.heard.assert_not_called()


def test_a_slow_machine_is_not_asked_twice(ear):
    ear._utterance_frames, ear._stream_samplerate = [np.ones(320, dtype=np.float32)] * 45, 16000
    ear._last_decode_seconds = listener_module.PROBE_LIMIT + 0.1
    ear._ask_if_called()
    assert ear._transcription_jobs_q.empty()
    ear._last_decode_seconds = 0.2
    ear._ask_if_called()
    assert ear._transcription_jobs_q.get_nowait().probe


def test_when_behind_the_latest_sentence_is_the_one_kept(ear):
    ear._transcription_jobs_q = queue.Queue(maxsize=2)
    ear._stream_samplerate = 16000
    ear.cfg.whisper_min_audio_duration = 0.1
    for level in (0.1, 0.2, 0.3):
        ear._utterance_frames, ear._silence_frames, ear.is_speech_active = [np.full(320, level, dtype=np.float32)] * 20, 0, True
        ear._finalize_utterance()
    assert [round(float(waiting.audio[0]), 1) for waiting in ear._transcription_jobs_q.queue] == [0.2, 0.3]


def test_speech_is_read_in_the_language_chosen(ear):
    asked = {}
    ear.model = SimpleNamespace(transcribe=lambda audio, **options: asked.update(options) or (iter(()), None))
    ear.cfg.whisper_no_speech_threshold, ear.cfg.whisper_language, ear.cfg.whisper_beam_size = 0.5, "pt", 3
    for device, beam in (("cuda", 3), ("cpu", 1)):
        ear._whisper_device = device
        ear._decode_faster_whisper(np.zeros(16000))
        assert (asked["language"], asked["beam_size"], asked["temperature"]) == ("pt", beam, 0.0)
    ear.cfg.whisper_language = ""
    ear._decode_faster_whisper(np.zeros(16000))
    assert asked["language"] is None


def test_too_slow_changes_to_a_lighter_model_and_says_so(ear, monkeypatch, capsys):
    loaded = []
    monkeypatch.setattr(listener_module, "_load_faster_whisper_model", lambda name, **options: loaded.append(name) or SimpleNamespace(model=SimpleNamespace(device="cpu")))
    monkeypatch.setattr(listener_module.threading, "Thread", lambda target, args, **_: SimpleNamespace(start=lambda: target(*args)))
    ear.cfg.whisper_adapt, ear._whisper_model_name, ear._whisper_device = True, "medium", "cpu"
    for said, read in ((2, 5), (0.5, 3), (2, 5), (2, 5), (2, 5)):    # a short "Jarvis" in between changes nothing
        ear._report_transcription_performance(said, read)
    assert loaded == ["small"] and ear._whisper_model_name == "small"
    assert '"state": "light"' in capsys.readouterr().out


def test_after_a_card_failure_it_goes_back_when_the_card_answers(ear, monkeypatch):
    working = SimpleNamespace(transcribe=lambda audio, **_: (iter(()), None), model=SimpleNamespace(device="cuda"))
    busy = [True]

    def load(name, **options):
        if busy[0]:
            raise RuntimeError("CUDA out of memory")
        return working

    monkeypatch.setattr(listener_module, "_load_faster_whisper_model", load)
    ear._whisper_device, ear._whisper_cpu_recovery_attempted, ear._gpu_retry_at = "cpu", True, time.monotonic() - 1
    ear._try_gpu_again()
    assert ear._whisper_device == "cpu" and ear._gpu_retry_at > time.monotonic()
    busy[0], ear._gpu_retry_at = False, time.monotonic() - 1
    ear._try_gpu_again()
    assert ear._whisper_device == "cuda" and ear.model is working and not ear._whisper_cpu_recovery_attempted


def test_a_voice_that_is_too_faint_is_told_once(ear, capsys):
    ear.cfg.voice_min_energy, ear._stream_samplerate = 0.02, 16000
    for _ in range(listener_module.FAINT_BEFORE_WARNING * 3):
        ear._utterance_frames, ear._silence_frames, ear.is_speech_active = [np.full(320, 0.005, dtype=np.float32)] * 20, 0, True
        ear._finalize_utterance()
    assert capsys.readouterr().out.count('"faint"') == 1


def test_a_listener_that_dies_says_why(ear, monkeypatch, capsys):
    monkeypatch.setattr(listener_module, "sd", SimpleNamespace(query_devices=lambda *a, **k: [{"name": "Caixa", "max_input_channels": 0}]))
    monkeypatch.setattr(listener_module, "np", np)
    ear.run()
    told = [json.loads(line[len(DXS_ISLAND_PREFIX):]) for line in capsys.readouterr().out.splitlines() if line.startswith(DXS_ISLAND_PREFIX)]
    assert [(t["state"], t.get("why")) for t in told] == [("loading", None), ("off", "none")]


# ── stopping him, settings and timings ──────────────────────────────────
@pytest.mark.parametrize("text, stops", [("para", True), ("Para!", True), ("Jarvis, para", True), ("para de falar", True), ("chega", True), ("manda pra mim e para o João", False), ("tá bom", True),
                                         ("tá bom o jogo de ontem né", False), ("stop", True)])
def test_he_stops_talking_in_portuguese(text, stops):
    assert is_stop_command(text.lower(), DXS_SEED_CONFIG["stop_commands"]) is stops


def test_an_installed_copy_gains_the_new_settings_and_keeps_its_own(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"dxs_seed_version": 1, "llm_provider": "ollama", "llm_chat_model": "meu", "endpoint_silence_ms": 900}), encoding="utf-8")
    assert seed_dxs_config(path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert (saved["llm_provider"], saved["llm_chat_model"], saved["endpoint_silence_ms"], saved["whisper_language"]) == ("ollama", "meu", 900, "pt")


def test_the_timings_hold_no_words(tmp_path):
    timings = VoiceTimings(tmp_path)
    timings.heard("cuda", "medium", 1.8, 0.31, True)
    timings.sent(time.time() - 0.5)
    text = (tmp_path / "voz-tempos.log").read_text(encoding="utf-8")
    assert "1.8s" in text and "0.31s" in text and "cuda" in text and len(text.splitlines()) == 2
    VoiceTimings(tmp_path / "nada").heard("cpu", "small", 1, 1, True)
    assert not (tmp_path / "nada").exists()
