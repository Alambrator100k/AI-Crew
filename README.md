# AI Crew — فريق موديلات مجاني تحت إدارة واحدة

فكرة المشروع: بدل ما تعتمد على موديل واحد، عندك **موظفين**. المدير (أنا) يقسّم الشغل،
كل موظف ياخد النوع اللي هو شاطر فيه، والنتيجة بتروح لموظف تاني **من شركة تانية** يراجعها،
وكل خطوة بتتسجل في دفتر (ledger) يبان فيه مين عمل إيه وامتى وبكام توكن.

كل الموديلات هنا **مجانية بالكامل** ومفاتيحها متخزنة في الخزنة. مفيش أي حاجة بفلوس.

## الموظفين

| الموظف | الشركة | شاطر في | الحالة |
| --- | --- | --- | --- |
| GPT-OSS 120B | Groq | كود، تحليل، مراجعة | شغال |
| GPT-OSS 20B | Groq | شغل سريع، تصنيف | شغال |
| Qwen 3.8 27B | Groq | كود، لغات | شغال |
| ALLaM 2 7B | Groq | عربي | شغال |
| Nemotron 3 Ultra 550B | OpenRouter | تحليل عميق + **المراجع** | شغال |
| Nemotron 3.5 Super VL | OpenRouter | صور وسكرين شوت | شغال |
| Gemma 4 31B | OpenRouter | كتابة وتلخيص | شغال |
| Nemotron 3 Nano Omni | OpenRouter | رأي تاني سريع | شغال |
| ScaleDown ToolCall | OpenRouter | استدعاء أدوات وJSON | شغال |
| Command A | Cohere | سياق 256k، كتابة | شغال |
| Aya Expanse 32B | Cohere | أقوى عربي مجاني في الفريق | شغال |
| Aya Vision 32B | Cohere | صور | شغال |
| Gemini 2.5 Flash | Google | سياق مليون + صور | موقوف: حساب جوجل محتاج تفعيل التحقق بخطوتين |
| Cerebras | Cerebras | سرعة عالية | موقوف: بيطلب كارت قبل أول طلب |

`python3 -m crew employees` بيطبع نفس الجدول من الكود، وده المصدر الحقيقي مش ورقة.

## التشغيل

```bash
# المفاتيح: ملف واحد بصلاحيات 600، والخزنة هي الأصل
export AI_CREW_KEYS=~/.config/ai-crew/keys.json

python3 -m crew doctor                     # مين بيرد دلوقتي فعلاً
python3 -m crew plan --role code --task "…" # مين هيتنفذ بالترتيب
python3 -m crew run --role code --review --task "اكتب دالة كذا"
python3 -m crew review --run-id 1
python3 -m crew panel --role reason --task "…" --size 3
python3 -m crew stats
python3 -m crew export --path evidence/ledger.json
```

## إزاي بيشتغل التوزيع

1. **الدور** (role) هو اللي بيحدد الموظف: `plan`, `code`, `review`, `reason`, `writer`,
   `arabic`, `multilingual`, `vision`, `long`, `fast`, `tools`.
2. كل موديل في `crew/registry.py` له وزن في كل دور. الراوتر بيرتب السلسلة بالأوزان
   وعدد التوكنز.
3. لو موديل فشل (429، 5xx، شبكة) الراوتر بينزل للي بعده في السلسلة، والفشل بيتسجل.
4. **المراجعة مش من نفس الشركة**: اللي كتب مش هو اللي بيراجع، عشان مايدافعش عن شغله.
5. المراجع بيرجع JSON فيه `verdict` و`score` و`issues` و`fix`، وده بيتسجل مع التشغيل.

## البنية

```
crew/registry.py   مين الموظفين وإيه نقاط قوتهم (مصدر واحد للحقيقة)
crew/client.py     الاتصال بالـAPI: OpenAI-compatible + Cohere، إعادة محاولة، rate limit
crew/router.py     التوزيع، السلسلة البديلة، المراجعة، panel
crew/ledger.py     SQLite: كل تشغيل وكل مراجعة
crew/cli.py        الأوامر
tests/             اختبارات بدون إنترنت (mock)
```

## حدود معروفة

- الحدود المجانية بتتغير. `doctor` هو اللي يقول الحقيقة دلوقتي، مش الجدول.
- OpenRouter المجاني ~50 طلب في اليوم من غير رصيد.
- Groq بيرفض أي موديل مش موجود في `GET /models`؛ القائمة بتتحدث من `doctor`.
- مفيش أي مسار بيصرف فلوس. المزوّد اللي بيطلب كارت بيظهر "موقوف" ومش بيتختار.