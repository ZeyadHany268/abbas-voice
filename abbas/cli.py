"""Command line entry point."""

from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler

from . import __version__, autostart
from .actions import ActionRunner
from .brain import Brain
from .config import Config, apply_llm_preset
from .llm import build_provider
from .selfcheck import run_selfcheck
from .tts import NullSpeaker

__all__ = ["main", "build_parser"]


def timer_check(out=print) -> int:
    """Prove both halves of the timer on this machine, and leave nothing behind.

    This exists because the notification and the scheduled task can only be
    tested on his own Windows. It shows the notification now, registers a task
    a few minutes out, reads it back the way the code does, and deletes it.
    """
    import time

    from . import notify

    out("1) الإشعار:")
    shown = notify.timer_toast("20 دقيقة")
    out("   " + ("وصل ✓" if shown else "فشل ✗ (شوف إن إشعارات PowerShell مش مقفولة)"))
    out("2) المهمة المجدولة:")
    name = notify.add_task(time.time() + 180, "20 دقيقة")
    if not name:
        out("   فشلت ✗")
        return 1
    out(f"   اتعملت: {name}")
    out(f"   الأمر: {notify._task_command('20 دقيقة')}")
    detail = notify.query_task(name)
    out(f"   قراءتها من schtasks: {detail or 'فشلت'}")
    removed = notify.remove_task(name)
    out(f"   اتشالت: {'أيوه ✓' if removed else 'لأ ✗'}")
    return 0 if shown and detail and removed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="abbas",
        description="عباس: مساعد صوتي عربي للويندوز",
    )
    parser.add_argument("--version", action="version", version=f"abbas {__version__}")
    parser.add_argument("--config", help="مسار ملف الإعدادات (افتراضي: %%APPDATA%%\\Abbas\\config.json)")
    parser.add_argument("--set", action="append", metavar="KEY=VALUE", help="تعديل إعداد، مثال: --set llm.provider=ollama")
    parser.add_argument("--llm", metavar="PROVIDER[:MODEL]", help="تظبيط سريع للمزود: ollama / openai / groq / openrouter / gemini / none")
    parser.add_argument("--selfcheck", action="store_true", help="افحص كل حاجة وقولي الناقص")
    parser.add_argument("--text", action="store_true", help="وضع النص: اكتب الأوامر بدل ما تتكلم")
    parser.add_argument("--ask", metavar="TEXT", help="نفذ أمر واحد واطلع")
    parser.add_argument("--say", metavar="TEXT", help="قول النص ده بصوت عالي")
    parser.add_argument("--dry-run", action="store_true", help="قول هتعمل إيه من غير ما تنفذ")
    parser.add_argument("--no-tray", action="store_true", help="من غير أيقونة التراي")
    parser.add_argument("--install-autostart", action="store_true", help="شغل مع الويندوز")
    parser.add_argument("--remove-autostart", action="store_true", help="شيل التشغيل مع الويندوز")
    parser.add_argument("--list-devices", action="store_true", help="اعرض أجهزة الصوت")
    parser.add_argument("--download-models", action="store_true", help="نزل موديلات Whisper دلوقتي")
    parser.add_argument("--make-icon", metavar="PATH", help="اكتب أيقونة .ico (بيستخدمها setup.ps1)")
    parser.add_argument("--install-voice", action="store_true", help="نزل الصوت العربي المحلي (61 ميجا، مرة واحدة)")
    parser.add_argument("--voice-status", action="store_true", help="اعرض صوت إيه متاح على الجهاز")
    parser.add_argument("--test-voice", action="store_true", help="اختبر كل محركات الصوت ووريني فين المشكلة")
    parser.add_argument("--timer-toast", metavar="TEXT", help="(داخلي) اعرض إشعار المؤقت واخرج")
    parser.add_argument("--timer-check", action="store_true", help="جرب إشعار المؤقت والمهمة المجدولة على الجهاز ده")
    parser.add_argument("--mic-check", action="store_true", help="سجل 5 ثواني ووريني مستوى الصوت وWhisper سمع إيه")
    parser.add_argument("--try-voices", action="store_true", help="اسمع كل الأصوات العربية المحلية واحد ورا التاني واختار")
    parser.add_argument("--log-level", default="INFO", help="DEBUG / INFO / WARNING / ERROR")
    return parser


def setup_logging(config: Config, level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("abbas")
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    for handler in list(logger.handlers):
        try:
            handler.close()
        except Exception:
            pass
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    try:
        config.log_dir().mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            config.log_dir() / "abbas.log",
            maxBytes=2_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    except OSError:
        pass

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    # DEBUG on the command line means "I want to see it", not "write it to a
    # file I will not open"
    console.setLevel(logging.DEBUG if logger.level <= logging.DEBUG else logging.WARNING)
    logger.addHandler(console)
    return logger


def _apply_settings(config: Config, args) -> None:
    if args.llm:
        provider, _, model = args.llm.partition(":")
        apply_llm_preset(config, provider, model or None)
    for item in args.set or []:
        key, _, value = item.partition("=")
        if not key:
            continue
        lowered = value.strip().lower()
        if lowered in {"true", "false"}:
            config.set(key.strip(), lowered == "true")
        else:
            try:
                config.set(key.strip(), int(value))
            except ValueError:
                config.set(key.strip(), value)


def _text_mode(config: Config, logger: logging.Logger, dry_run: bool) -> int:
    runner = ActionRunner(config, log=logger, dry_run=dry_run)
    speaker = NullSpeaker()
    brain = Brain(config, runner=runner, speaker=speaker, log=logger)
    print("وضع النص. اكتب أمرك (أو 'خروج').")
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in {"خروج", "exit", "quit", "q"}:
            return 0
        plan = brain.plan(line)
        print(f"[{plan.intent.kind}] {plan.intent.describe()}" + (f"  ({plan.source})" if plan.source != "rule" else ""))
        brain.handle(line)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = build_parser()
    args = parser.parse_args(argv)

    config = Config.load(args.config)
    first_run = not config.path.exists()
    _apply_settings(config, args)
    logger = setup_logging(config, args.log_level)

    if args.set or args.llm:
        path = config.save()
        print(f"اتحفظ: {path}")
        modes = (
            args.selfcheck, args.text, args.ask, args.say, args.list_devices,
            args.download_models, args.make_icon, args.install_autostart,
            args.remove_autostart, args.install_voice, args.voice_status,
            args.test_voice, args.try_voices, args.mic_check, args.timer_toast,
            args.timer_check,
        )
        if not any(modes):
            return 0

    if args.selfcheck:
        return run_selfcheck(config)

    if args.timer_toast:
        from .notify import timer_toast

        # what the scheduled task runs: the notification, then straight out
        timer_toast(args.timer_toast)
        return 0

    if args.timer_check:
        return timer_check()

    if args.mic_check:
        from .audio import mic_check

        return mic_check(config, log=logger)

    if args.list_devices:
        from .audio import list_input_devices

        devices = list_input_devices()
        print("\n".join(devices) if devices else "مفيش أجهزة إدخال.")
        return 0

    if args.install_autostart:
        ok = autostart.enable()
        print("تمام، عباس هيشتغل مع الويندوز." if ok else "مقدرتش أظبط التشغيل التلقائي.")
        return 0 if ok else 1

    if args.remove_autostart:
        autostart.disable()
        print("شلت التشغيل مع الويندوز.")
        return 0

    if args.download_models:
        from .stt import Transcriber

        for size in (config.get("stt.wake_model", "tiny"), config.get("stt.model", "small")):
            print(f"بننزل موديل {size} ...")
            Transcriber(model_size=str(size), log=logger).load()
        print("تمام، الموديلات جاهزة.")
        return 0

    if args.install_voice:
        from .tts import install_piper_voice

        model = install_piper_voice(config, log=logger)
        if model is None:
            print("التنزيل فشل. جرّب تاني، أو نزّل الملف يدوي من rhasspy/piper-voices.")
            return 1
        config.set("tts.piper_voice", str(model))
        config.save()
        print("بعد كده: python -m abbas --set tts.engine=piper  لو عايز تلغي النت خالص")
        return 0

    if args.test_voice:
        from .tts import diagnose

        print("بختبر الصوت خطوة خطوة:\n")
        problems = 0
        for label, ok, detail in diagnose(config, log=logger):
            mark = "OK  " if ok else "FAIL"
            print(f"  [{mark}] {label}: {detail}")
            if not ok:
                problems += 1
        print()
        print("دلوقتي هتسمع جملة واحدة من المحرك اللي هيشتغل فعلاً:")
        from .tts import Speaker

        speaker = Speaker(config, log=logger)
        speaker.say("أهلاً يا زياد، أنا عباس")
        print(f"الصوت اللي اتكلم: {speaker.last_engine or 'مفيش صوت'}")
        print()
        print("لو edge فشل و Azure مفيش مفتاح، شوف docs/TROUBLESHOOTING.md قسم الصوت.")
        return 0 if problems == 0 else 1

    if args.try_voices:
        from .tts import audition_voices

        audition_voices(config, log=logger)
        return 0

    if args.voice_status:
        from .tts import describe_voices

        report = describe_voices(config)
        print(f"engine: {report['engine']}")
        print(f"piper package: {'موجود' if report['piper_package'] else 'مش متسطب'}")
        print(f"piper voice: {report['piper_model'] or 'مش متحمل (شغل --install-voice)'}")
        from .tts import ARABIC_VOICES, voices_dir

        installed = {p.name for p in voices_dir().glob("*.onnx")}
        print("الأصوات العربية المتاحة:")
        for key, info in ARABIC_VOICES.items():
            mark = "متحمل" if str(info["onnx"]) in installed else f"مش متحمل (~{info['mb']} ميجا)"
            print(f"  {key:8} {info['label']}  [{mark}]")
        print("عشان تسمعهم كلهم: python -m abbas --try-voices")
        print(f"sapi arabic voices: {', '.join(report['sapi_arabic']) if report['sapi_arabic'] else 'مفيش'}")
        return 0

    if args.make_icon:
        from .tray import make_icon_image

        image = make_icon_image(256)
        image.save(args.make_icon, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        print(f"اتكتبت: {args.make_icon}")
        return 0

    if args.say:
        from .tts import Speaker

        speaker = Speaker(config, log=logger)
        speaker.say(args.say)
        print(f"الصوت: {speaker.last_engine or 'مفيش صوت'}")
        return 0

    if args.ask:
        runner = ActionRunner(config, log=logger, dry_run=args.dry_run)
        speaker = NullSpeaker()
        brain = Brain(config, runner=runner, speaker=speaker, provider=build_provider(config), log=logger)
        plan = brain.plan(args.ask)
        print(f"[{plan.intent.kind}] {plan.intent.describe()}")
        result = brain.handle(args.ask)
        if result is not None:
            print(f"النتيجة: {result.spoken}")
        return 0

    if args.text:
        return _text_mode(config, logger, args.dry_run)

    # default: run the assistant
    from .assistant import Assistant, preflight

    if first_run:
        print("أول تشغيل، بنفحص كل حاجة الأول:\n")
        run_selfcheck(config)
        try:
            config.save()
        except OSError:
            pass

    ok, message = preflight(config)
    if not ok:
        print(message)
        return 1

    assistant = Assistant(config, log=logger, dry_run=args.dry_run)
    assistant.start_hotkey()

    if args.no_tray or not config.get("ui.tray", True):
        try:
            assistant.run()
        except KeyboardInterrupt:
            assistant.stop()
        return 0

    import threading

    try:
        from .tray import run_tray
    except ImportError:
        print("أيقونة التراي مش متاحة (pystray / pillow)، هشغل من غيرها.")
        run_tray = None

    if run_tray is None:
        try:
            assistant.run()
        except KeyboardInterrupt:
            assistant.stop()
        return 0

    thread = threading.Thread(target=assistant.run, daemon=True)
    thread.start()
    try:
        run_tray(assistant, config, log=logger)
    finally:
        assistant.stop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
