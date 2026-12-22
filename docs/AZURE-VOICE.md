# الصوت المصري على Azure (نفس صوت edge بالظبط، من غير websocket)

`edge-tts` بيوصل لأصوات مايكروسوفت عن طريق websocket، وده اللي بيتقفل على بعض الشبكات (خطأ 1006).
Azure Speech بيقدّم **نفس الأصوات العصبية** (`ar-EG-ShakirNeural` و `ar-EG-SalmaNeural`) على HTTPS عادي،
فمفيش websocket يتقفل، ونفس الجودة بالظبط.

## التكلفة

- الطبقة المجانية **F0**: نص مليون حرف شهريًا، مجانًا بشكل دائم (مش 30 يوم زي الكريدت).
- بعد كده الطبقة المدفوعة: 15 دولار لكل مليون حرف.
- نص مليون حرف ≈ 5000 رد بمتوسط 100 حرف، يعني حوالي 160 رد في اليوم. كفاية لاستخدام شخصي.
- المصدر: https://azure.microsoft.com/en-us/pricing/details/cognitive-services/speech-services/

## الخطوات (10 دقايق)

1. **حساب**: افتح https://azure.microsoft.com/free وسجّل. محتاج كارت للتحقق من الهوية (F0 نفسه مش بيتخصم منه حاجة)،
   وإيميل، وتأكيد برقم موبايل.
2. من بوابة Azure: **Create a resource** → ابحث عن **Speech** → اختار **Speech** (Microsoft) → **Create**.
3. املأ:
   - **Subscription**: اللي اتعمل مع الحساب.
   - **Resource group**: جديد، اسمه `abbas`.
   - **Region**: **UAE North** (`uaenorth`) — أقرب منطقة لمصر بتدعم تحويل النص لصوت.
   - **Name**: `abbas-speech`.
   - **Pricing tier**: **Free F0**. لو مش ظاهر، يبقى الحساب استهلك المورد المجاني بتاعه أو العرض مش متاح له،
     وساعتها إما `Standard S0` (مدفوع) أو تسيبها على gTTS.
4. **Review + create** → **Create** → استنى دقيقة → **Go to resource**.
5. من القائمة الشمال: **Keys and Endpoint**. انسخ **KEY 1** و **Region** (لازم تكون `uaenorth`).

## المنطقة: اختار إيه

**UAE North (`uaenorth`)** هي الأقرب لمصر وفيها الأصوات العصبية العربية. أي منطقة تانية في
[قائمة مايكروسوفت](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/regions) فيها neural TTS هتشتغل برضه،
بس المهم إن **نفس** المنطقة اللي جنب المفتاح تكتبها في `tts.azure_region` (المفتاح مربوط بمنطقته، ولو غلطت هترجع 401).

## توصيله بعباس

مع إغلاق عباس، من فولدر المشروع:

```powershell
.\.venv\Scripts\python.exe -m abbas --set tts.azure_key=المفتاح_بتاعك
.\.venv\Scripts\python.exe -m abbas --set tts.azure_region=uaenorth
.\.venv\Scripts\python.exe -m abbas --set tts.http_timeout_seconds=20
.\.venv\Scripts\python.exe -m abbas --set tts.engine=azure
.\.venv\Scripts\python.exe -m abbas --test-voice
```

`tts.http_timeout_seconds=20` مهم لو الشبكة بطيئة: الافتراضي 6 ثواني، وبعض الخطوط بتحتاج أكتر.
وفي `engine=azure` الترتيب بيبقى: azure ← gTTS ← piper ← SAPI، يعني لو Azure وقع في نص الشغل مش هتبقى أخرس.

آخر سطر من `--test-voice` بيقولك الصوت اللي اتكلم فعلاً، والمفروض يكون `azure`.
ولو عايز صوت ست بدل راجل: `--set tts.azure_voice=ar-EG-SalmaNeural`.

المفتاح بيتخزن في `config.json` على جهازه بس، والملف ده مستثنى من git فمش بيروح للريبو.

## لو حصلت مشكلة

- **401 / 403**: المفتاح غلط، أو المنطقة مش مطابقة. المفتاح مربوط بمنطقة المورد، فلازم `tts.azure_region`
  تكون نفس المنطقة اللي جنب المفتاح في البوابة.
- **"Azure رجع صوت فاضي"**: الصوت مش مدعوم على الطبقة دي، أو الحصة الشهرية خلصت.
- **بطء أول رد**: أول طلب بيفتح اتصال جديد؛ بعد كده الملفات بتتخزن في الكاش فالتكرار أسرع.
- **صوت مش موجود (`Invalid voice`)**: الموارد بتقدّم `ar-EG-ShakirNeural` و `ar-EG-SalmaNeural`. لو واحدة منهم رجعت خطأ،
  جرّب التانية بـ `--set tts.azure_voice=ar-EG-SalmaNeural`، ولو الاتنين لأ يبقى غيّر المنطقة (مورد جديد مجاني).

## قياس السرعة

```powershell
Measure-Command { .\.venv\Scripts\python.exe -m abbas --say "أهلاً يا زياد، أنا عباس" } | Select-Object TotalSeconds
```

ده بيقيس العملية كلها من أول ما بايثون يقوم، فلو طلع أقل من 4 ثواني يبقى الصوت سريع كفاية للاستخدام.
