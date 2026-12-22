"""Speaking: engine choice, the edge circuit breaker, and the local fallback."""

import asyncio
import io
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from abbas.config import Config  # noqa: E402
from abbas import tts  # noqa: E402
from abbas.tts import NullSpeaker, Speaker, describe_voices, piper_model_path  # noqa: E402


class Recorder:
    def __init__(self):
        self.played = []

    def __call__(self, samples, samplerate):
        self.played.append((len(samples), samplerate))


def speaker(engine="auto", play=None, edge_synth=None, voices=None):
    cfg = Config({"tts": {"engine": engine, "piper_voice": "", "edge_timeout_seconds": 1}})
    return Speaker(cfg, play=play or Recorder(), edge_synth=edge_synth)


class EngineTests(unittest.TestCase):
    def test_engine_none_only_prints(self):
        sp = speaker("none")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            sp.say("أهلاً")
        self.assertIn("أهلاً", buffer.getvalue())
        self.assertEqual(sp._play_impl.played, [])

    def test_no_voice_at_all_falls_back_to_text(self):
        play = Recorder()
        sp = speaker("piper", play=play)
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.gettempdir()) / "no-such-voices"):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                sp.say("مفيش صوت")
        self.assertEqual(play.played, [])
        self.assertIn("مفيش صوت", buffer.getvalue())
        self.assertIn("--install-voice", buffer.getvalue())

    def test_edge_failure_switches_to_local_for_the_cooldown(self):
        calls = {"edge": 0}

        def failing_edge(text):
            calls["edge"] += 1
            raise OSError("connection closed")

        sp = speaker("auto", edge_synth=failing_edge)
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.gettempdir()) / "no-such-voices"):
            with redirect_stdout(io.StringIO()):
                sp.say("أول رد")
                sp.say("تاني رد")
                sp.say("تالت رد")
        # one attempt only, then the breaker keeps it away
        self.assertEqual(calls["edge"], 1)

    def test_edge_success_does_not_trip_the_breaker(self):
        calls = {"edge": 0}

        def good_edge(text):
            calls["edge"] += 1
            return Path("/tmp/does-not-matter.mp3")

        sp = speaker("auto", edge_synth=good_edge)
        sp._play_file = lambda path: None  # no soundcard in tests
        with redirect_stdout(io.StringIO()):
            sp.say("أهلاً")
            sp.say("تاني")
        self.assertEqual(calls["edge"], 2)
        self.assertEqual(sp._edge_down_until, 0.0)

    def test_pinned_piper_never_touches_the_network(self):
        calls = {"edge": 0}

        def edge(text):  # pragma: no cover - must not run
            calls["edge"] += 1
            raise AssertionError("pinned piper should not call edge")

        sp = speaker("piper", edge_synth=edge)
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.gettempdir()) / "no-such-voices"):
            with redirect_stdout(io.StringIO()):
                sp.say("أهلاً")
        self.assertEqual(calls["edge"], 0)


class NetworkEngineTests(unittest.TestCase):
    def test_azure_without_a_key_falls_through_to_the_next_engine(self):
        sp = speaker("azure")

        def no_network(text):
            raise OSError("offline")

        sp._synth_gtts_file = no_network
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.gettempdir()) / "no-such-voices"):
            with redirect_stdout(io.StringIO()):
                sp.say("أهلاً")
        # no azure key, no gtts, no piper, no sapi: nothing played, nothing crashed
        self.assertEqual(sp._play_impl.played, [])

    def test_azure_request_needs_a_key(self):
        sp = speaker("azure")
        with self.assertRaises(RuntimeError):
            sp._synth_azure_file("أهلاً")

    def test_gtts_failure_trips_its_own_breaker(self):
        sp = speaker("gtts")
        calls = {"n": 0}

        def boom(text):
            calls["n"] += 1
            raise OSError("blocked")

        sp._synth_gtts_file = boom
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.gettempdir()) / "no-such-voices"):
            with redirect_stdout(io.StringIO()):
                sp.say("أول")
                sp.say("تاني")
        self.assertEqual(calls["n"], 1)
        self.assertGreater(sp._gtts_down_until, 0)

    def test_edge_breaker_does_not_block_azure(self):
        sp = speaker("auto")
        sp.azure_key = "k"
        sp._edge_down_until = float("inf")
        played = sp._play_impl.played
        sp._synth_azure_file = lambda text: Path("/tmp/fake.mp3")
        sp._play_file = lambda path: played.append((1, 24000))
        self.assertTrue(sp._speak_azure("أهلاً"))


class EdgeSynthesisTests(unittest.TestCase):
    def _fake_edge(self, delay=1.0):
        class FakeCommunicate:
            def __init__(self, *args, **kwargs):
                pass

            async def save(self, path):
                with open(path, "wb") as handle:
                    handle.write(b"ID3")
                await asyncio.sleep(delay)

        return types.SimpleNamespace(Communicate=FakeCommunicate)

    def test_a_timeout_is_readable_and_leaves_nothing_behind(self):
        folder = Path(tempfile.mkdtemp())
        sp = speaker("edge")
        sp.edge_timeout = 0.05
        with mock.patch.dict(sys.modules, {"edge_tts": self._fake_edge()}), mock.patch.object(
            tts, "cache_dir", lambda: folder
        ):
            with self.assertRaises(TimeoutError) as caught:
                sp._synth_edge_file("أهلاً")
        message = str(caught.exception)
        self.assertTrue(message.strip(), "the timeout must carry a message")
        self.assertIn("ثانية", message)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), [])

    def test_a_half_written_file_is_never_returned_as_cache(self):
        folder = Path(tempfile.mkdtemp())
        sp = speaker("edge")
        sp.edge_timeout = 0.05
        cached = sp._cache_path("أهلاً")
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(b"")  # what a killed download used to leave
        with mock.patch.dict(sys.modules, {"edge_tts": self._fake_edge()}), mock.patch.object(
            tts, "cache_dir", lambda: folder
        ):
            with self.assertRaises(TimeoutError):
                sp._synth_edge_file("أهلاً")

    def test_fresh_ignores_the_cache(self):
        folder = Path(tempfile.mkdtemp())
        sp = speaker("edge")
        with mock.patch.object(tts, "cache_dir", lambda: folder):
            cached = sp._cache_path("أهلاً")
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(b"old audio")
            seen = {}

            class FakeCommunicate:
                def __init__(self, *args, **kwargs):
                    pass

                async def save(self, path):
                    seen["path"] = str(path)
                    with open(path, "wb") as handle:
                        handle.write(b"new audio")

            with mock.patch.dict(sys.modules, {"edge_tts": types.SimpleNamespace(Communicate=FakeCommunicate)}):
                out = sp._synth_edge_file("أهلاً", fresh=True)
        self.assertTrue(seen["path"].endswith(".part"))
        self.assertEqual(out.read_bytes(), b"new audio")


class PlaybackTests(unittest.TestCase):
    def test_playback_falls_back_to_windows_mci(self):
        sp = speaker("edge")
        played = []

        def broken_soundfile(path):
            raise RuntimeError("LibsndfileError: Format not recognised")

        sp._play_with_soundfile = broken_soundfile
        sp._play_with_windows_mci = lambda path: played.append(str(path))
        with mock.patch.object(tts, "cache_dir", lambda: Path(tempfile.gettempdir())):
            sp._play_file(Path("/tmp/x.mp3"))
        self.assertEqual(len(played), 1)

    def test_playback_raises_when_every_method_fails(self):
        sp = speaker("edge")
        sp._play_with_soundfile = lambda path: (_ for _ in ()).throw(RuntimeError("no mp3"))
        sp._play_with_windows_mci = lambda path: (_ for _ in ()).throw(RuntimeError("no mci"))
        with self.assertRaises(RuntimeError):
            sp._play_file(Path("/tmp/x.mp3"))

    def test_the_engine_that_spoke_is_recorded(self):
        sp = speaker("edge")
        sp._edge_synth = lambda text: Path("/tmp/x.mp3")
        sp._play_file = lambda path: None
        sp.say("أهلاً")
        self.assertEqual(sp.last_engine, "edge")

    def test_a_failed_edge_is_reported_as_piper(self):
        sp = speaker("edge")

        def broken(text):
            raise OSError("no net")

        def piper_ok(text):
            return True

        sp._edge_synth = broken
        sp._speak_piper = piper_ok
        sp.say("أهلاً")
        self.assertEqual(sp.last_engine, "piper")


class BackoffTests(unittest.TestCase):
    def test_backoff_starts_short_and_grows(self):
        sp = speaker("auto")
        first = sp._cooldown("edge")
        sp._net_failures["edge"] = 2
        second = sp._cooldown("edge")
        sp._net_failures["edge"] = 99
        capped = sp._cooldown("edge")
        self.assertEqual(first, 30)
        self.assertEqual(second, 60)
        self.assertLessEqual(capped, 900)

    def test_success_clears_the_failures(self):
        sp = speaker("auto")
        sp._trip("edge")
        sp._trip("edge")
        self.assertEqual(sp._net_failures["edge"], 2)
        sp._recovered("edge")
        self.assertEqual(sp._net_failures["edge"], 0)

    def test_edge_is_retried_after_the_short_cooldown(self):
        calls = {"n": 0}
        state = {"fail": True}

        def flaky(text):
            calls["n"] += 1
            if state["fail"]:
                raise OSError("transient")
            return Path("/tmp/x.mp3")

        sp = speaker("auto", edge_synth=flaky)
        sp._play_file = lambda path: None
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.gettempdir()) / "no-such-voices"):
            with redirect_stdout(io.StringIO()):
                sp.say("أول")
                # simulate the cooldown passing
                sp._edge_down_until = 0.0
                state["fail"] = False
                sp.say("تاني")
        self.assertEqual(calls["n"], 2)


class VoiceCatalogTests(unittest.TestCase):
    def test_every_voice_has_what_it_needs_to_download(self):
        for name, info in tts.ARABIC_VOICES.items():
            for key in ("label", "repo", "onnx", "config", "mb"):
                self.assertIn(key, info, f"{name} ناقصه {key}")
            self.assertTrue(str(info["onnx"]).endswith(".onnx"))
            self.assertTrue(str(info["config"]).endswith(".onnx.json"))

    def test_two_voices_never_share_a_file(self):
        names = [info["onnx"] for info in tts.ARABIC_VOICES.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_an_unknown_voice_is_refused_politely(self):
        said = []
        with mock.patch.object(tts, "voices_dir", lambda: Path(tempfile.mkdtemp())):
            self.assertIsNone(tts.install_voice("nope", out=said.append))
        self.assertTrue(any("المتاح" in line for line in said))

    def test_audition_plays_each_installed_voice_and_offers_the_set_line(self):
        import numpy as np

        folder = Path(tempfile.mkdtemp())
        (folder / "ar_JO-SA_dii-high.onnx").write_bytes(b"x" * 1_000_001)

        class FakeVoice:
            class config:
                sample_rate = 22050

            @staticmethod
            def load(path):
                return FakeVoice()

            def synthesize(self, text, syn_config=None):
                chunk = types.SimpleNamespace(audio_int16_array=np.zeros(2205, dtype=np.int16))
                return [chunk]

        fake_piper = types.SimpleNamespace(
            PiperVoice=FakeVoice, SynthesisConfig=lambda **kwargs: None
        )
        spoken = []
        lines = []
        sp = speaker("piper")
        sp._play_audio = lambda samples, rate: spoken.append(rate)
        with mock.patch.dict(sys.modules, {"piper": fake_piper}), mock.patch.object(
            tts, "voices_dir", lambda: folder
        ):
            picked = tts.audition_voices(
                sp.config, out=lines.append, names=["dii"], speaker=sp
            )
        self.assertEqual([name for name, _ in picked], ["dii"])
        self.assertEqual(spoken, [22050])
        self.assertTrue(any("--set tts.piper_voice" in line for line in lines))


class VoiceDiscoveryTests(unittest.TestCase):
    def test_describe_voices_shape(self):
        report = describe_voices(Config({}))
        self.assertIn("engine", report)
        self.assertIn("piper_package", report)
        self.assertIn("piper_model", report)
        self.assertIn("sapi_arabic", report)
        self.assertIsInstance(report["sapi_arabic"], list)

    def test_piper_model_path_uses_the_config_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "voice.onnx"
            model.write_bytes(b"x")
            cfg = Config({"tts": {"piper_voice": str(model)}})
            self.assertEqual(piper_model_path(cfg), model)

    def test_piper_model_path_missing_override_returns_none(self):
        cfg = Config({"tts": {"piper_voice": "/nope/none.onnx"}})
        self.assertIsNone(piper_model_path(cfg))

    def test_install_voice_is_a_no_op_when_the_file_is_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / f"{tts.PIPER_VOICE}.onnx"
            model.write_bytes(b"0" * 1_000_001)
            with mock.patch.object(tts, "voices_dir", lambda: Path(tmp)):
                result = tts.install_piper_voice(Config({}), out=lambda *_: None)
            self.assertEqual(result, model)

class CachedAckTests(unittest.TestCase):
    """The acknowledgement is synthesized once, in the voice in use."""

    def test_the_cache_key_follows_the_voice(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "one.onnx"
            second = Path(tmp) / "two.onnx"
            first.write_bytes(b"x")
            second.write_bytes(b"x")
            a = Speaker(Config({"tts": {"engine": "piper", "piper_voice": str(first)}}))
            b = Speaker(Config({"tts": {"engine": "piper", "piper_voice": str(second)}}))
            c = Speaker(Config({"tts": {"engine": "piper", "piper_voice": str(first)}}))
            self.assertNotEqual(a._piper_cache_path("لحظة"), b._piper_cache_path("لحظة"))
            self.assertEqual(a._piper_cache_path("لحظة"), c._piper_cache_path("لحظة"))

    def test_a_slower_voice_is_a_different_cache_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "one.onnx"
            model.write_bytes(b"x")
            base = {"tts": {"engine": "piper", "piper_voice": str(model)}}
            a = Speaker(Config(base))
            b = Speaker(Config({"tts": {"engine": "piper", "piper_voice": str(model), "piper_length_scale": 1.3}}))
            self.assertNotEqual(a._piper_cache_path("لحظة"), b._piper_cache_path("لحظة"))

    def test_the_warm_phrases_include_the_acknowledgement(self):
        self.assertIn("لحظة", tts.ACK_PHRASES)

    def test_precache_survives_a_machine_without_piper(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "one.onnx"
            model.write_bytes(b"x")
            sp = Speaker(Config({"tts": {"engine": "piper", "piper_voice": str(model)}}))
            with mock.patch.object(sp, "_load_piper", lambda: None):
                sp.precache()  # must not raise and must not block


class NullSpeakerTests(unittest.TestCase):
    def test_collects_what_it_said(self):
        sp = NullSpeaker(echo=False)
        sp.say("واحد")
        sp.say("اتنين")
        self.assertEqual(sp.spoken, ["واحد", "اتنين"])


if __name__ == "__main__":
    unittest.main()
