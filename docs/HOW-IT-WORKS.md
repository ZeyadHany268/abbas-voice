# إزاي بيشتغل

## الصورة الكبيرة

```
المايك
  |  مقاطع صوت 16kHz
  v
EnergyVAD  ---- بيقطع الكلام لمقاطع، وبيتعلم ضوضاء الاوضة الاول
  v
Whisper tiny  -- نص قصير: "عباس" أو "عباس افتح يوتيوب"
  v
WakeMatcher  --- الاسم لوحده؟ ولا الاسم + فعل أمر؟
  |                    |
  | مش الاسم           | الاسم
  v                    v
(يتجاهل)          لو فيه أمر: نمشي على طول
                  لو مفيش: بيب + "أيوه؟" + يستنى أمر
                        v
                  Whisper small -- نص الأمر
                        v
                  NLU (قواعد محلية) -- قصد مفهوم؟
                        | نعم                | لأ
                        v                    v
                  Safety (خطير؟)        LLM (لو متظبط)
                        |                    v
                        v              نفس الـ Safety
                  ActionRunner -- ينفذ (أو dry-run)
                        v
                  TTS -- يرد بالعربي
```

## الملفات

| الملف | مسؤول عن |
|---|---|
| `abbas/audio.py` | فتح المايك، VAD، تجميع المقطع |
| `abbas/wake.py` | قرار "ده بينادي عليه ولا لأ" |
| `abbas/stt.py` | faster-whisper، موديلين: واحد للاسم وواحد للأوامر |
| `abbas/nlu.py` | تحويل الجملة العربية لـ `Intent` بقواعد regex |
| `abbas/apps.py` | كتالوج البرامج والمواقع + تحويل الاسم لخطة تشغيل |
| `abbas/safety.py` | إيه الخطير، إيه اللي محتاج تأكيد، أيوه/لأ |
| `abbas/actions.py` | التنفيذ الحقيقي، ووضع dry-run لكل حاجة |
| `abbas/llm.py` | Ollama و OpenAI-compatible، وقراءة رد الموديل |
| `abbas/brain.py` | التوصيل: قاعدة -> موديل -> تأكيد -> تنفيذ |
| `abbas/assistant.py` | الحلقة الرئيسية، الهوت كي، حوار التأكيد |
| `abbas/tts.py` | الكلام: edge (نت) ثم piper (محلي أوفلاين) ثم SAPI (ويندوز)، مع كاش وقاطع للشبكة الوحشة |
| `abbas/tray.py` | أيقونة التراي والقائمة |
| `abbas/autostart.py` | مفتاح HKCU Run |
| `abbas/selfcheck.py` | فحص أول تشغيل |
| `abbas/cli.py` | أوامر الطرفية |

## ليه القواعد قبل الموديل؟

عشان السرعة والخصوصية: `افتح يوتيوب` مش محتاجة موديل، و`علي الصوت` لازم ترد في أقل من نص ثانية.
القواعد بتغطي الأوامر الشائعة، والموديل بيتكفل بالباقي بس.

## الـ Intent

كل أمر بيتحول لـ `Intent` واحد:

```python
Intent(kind="open_site", target="youtube", extra={"url": "https://www.youtube.com"})
```

الأنواع: `open_app`, `open_site`, `search_web`, `search_site`, `type_text`, `run_command`,
`volume`, `screenshot`, `timer`, `time`, `date`, `media`, `lock`, `shutdown`, `restart`,
`delete`, `send`, `stop`, `help`, `greeting`, `repeat`, `ask`.

## إزاي تضيف أمر جديد

مثال: أمر "اقلب الشاشة".

**١) في `abbas/nlu.py`** ضيف قاعدة قبل آخر `return`:

```python
if "اقلب الشاشه" in norm:
    return Intent("rotate_screen", raw=raw)
```

**٢) في `abbas/actions.py`** ضيف الدالة وسجّلها في `execute`:

```python
def _rotate_screen(self, intent: Intent) -> ActionResult:
    if self.dry_run:
        return self._dry(intent)
    # ... التنفيذ الحقيقي
    return ActionResult(True, "قلبت الشاشة.")
```

وفي `execute`:

```python
"rotate_screen": self._rotate_screen,
```

وفي `Intent.describe()` في `nlu.py` ضيف سطر عربي بيوصف الأمر (بيستخدمه `--dry-run`).

**٣) في `tests/test_nlu.py`** ضيف الحالة:

```python
("اقلب الشاشة", "rotate_screen"),
```

وبعدين:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

## إزاي تضيف برنامج أو موقع

في `abbas/apps.py`:

```python
AppSpec("notion", ("نوشن", "notion"), which=("notion.exe",)),
SiteSpec("vercel", ("فيرسل", "vercel"), "https://vercel.com/dashboard"),
```

- `command=` للأوامر المباشرة (`("calc.exe",)`).
- `which=` لو البرنامج بييجي في الـ PATH (`("code.cmd",)`).
- `uri=` لحاجة بتتفتح بـ protocol (`"ms-settings:"`).
- `folder=` لفولدر في `%USERPROFILE%` (`"Downloads"`).

## الأمان

- `safety.needs_confirmation(intent, config, from_llm)` بيقرر لو محتاج "أيوه".
- أي `run_command` جاي من الموديل بيتأكد منه دايمًا، حتى لو الأمر نفسه مش في قائمة الخطر.
- المسح بيروح سلة المحذوفات (`send2trash`) مش مسح نهائي.

## وضع dry-run

`ActionRunner(dry_run=True)` بيخلي كل دالة ترجع وصف اللي هتعمله بدل ما تنفذه.
ده اللي بيخلي التستات تشتغل على أي نظام من غير مايك ولا ويندوز:

```python
runner = ActionRunner(Config({}), dry_run=True, platform="win32")
runner.execute(nlu.parse("خد سكرين شوت"))
# ActionResult(ok=True, spoken="أصور الشاشة وأحفظها في ...png", detail="dry-run")
```

## التستات

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
```

- `test_wake.py`: الكلمة بتصحّي في الحالات الصح وبتسكت في الكلام العادي.
- `test_nlu.py`: جدول جمل عربية -> الأنواع المتوقعة.
- `test_safety.py`: الأوامر الخطيرة والتأكيد.
- `test_actions.py`: كل أمر في وضع dry-run، ورفض أوامر ويندوز على غير ويندوز.
- `test_llm.py`: قراءة رد الموديل وشكل الطلبات.
- `test_brain.py`: القواعد -> الموديل -> التأكيد.
- `test_audio_vad.py`: VAD على موجات صوت صناعية.
- `test_imports.py`: كل الموديولات بتتحمل، ومفيش حاجة ويندوز بتتحمل وقت الاستيراد.
