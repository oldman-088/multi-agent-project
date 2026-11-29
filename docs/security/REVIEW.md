# سجل مراجعة الأمان — NEXUS AGENT OS

## مراجعة 2026-11-29 — مراجعة مكتبية للشجرة المحلية

- **النطاق:** مراجعة وثائقية للشيفرة الموجودة على `7d2642929668ccd1b1d087e9afdf5515daab9d7e` أثناء إعداد هذه المجموعة. جرى الاطلاع على auth/dependencies/config/security، routes، Tool Gateway، health/WebSocket، Bridge protocol/service، userscript، إعداد Vite/CI. ليست مراجعة مستقلة ولا اختبار اختراق.
- **المنفذ:** عامل التوثيق؛ لم تُجرَ مراجعة ثانية مستقلة.
- **الاختبارات:** سجل الأوامر ونتائجها في `docs/DEVELOPMENT_LOG.md`. نجاح suite لا يزيل البنود أدناه.
- **مرجع السياسة:** `docs/SPEC.md §3` و`docs/security/SECURITY.md`.

### النتائج المفتوحة

| ID | الخطورة | النتيجة | الدليل | الإجراء المطلوب |
|---|---|---|---|---|
| SEC-01 | High قبل النشر | إعدادات backend تتضمن JWT/encryption development defaults معروفة؛ لا تظهر بوابة startup ترفضها تلقائيًا في بيئة production. | `backend/app/core/config.py` و`backend/app/core/security.py` | إضافة فحص إعداد production يفشل مغلقًا، إدارة/تدوير الأسرار، واختبار رفض default values قبل أي نشر خارجي. |
| SEC-02 | High قبل النشر | جلسة cookie تفتقد `Secure` صراحةً. | `_set_session_cookie` في `backend/app/api/routes_auth.py` | فرض HTTPS في deployment وإضافة خيار secure cookie محكوم بالبيئة مع اختبار لا يضعه على HTTP dev فقط. |
| SEC-03 | Medium | WebSocket `/ws/runs/{run_id}` يقبل bearer token في query string، وقد يتسرب إلى سجلات URL/المراقبة. | `backend/app/main.py` | تفضيل cookie/آلية handshake لا تضع token في URL، ومنع تسجيل query string واختبار السلوك البديل. |
| SEC-04 | Medium | فحص Origin في run WebSocket يرفض origin غير المسموح عندما يكون موجودًا، لكنه لا يرفض غيابه. | `backend/app/main.py` | اشتراط Origin لواجهات browser-facing حسب threat model، مع allowlist دقيقة واختبار Origin الغائب/الخاطئ. |
| SEC-05 | High / capability gap | Bridge service داخل العملية؛ لا يوجد listener WebSocket مستقل موثق ولا مسار pairing/userscript من البداية للنهاية قابل للتشغيل. | `integrations/browser_bridge/`, `integrations/userscript/`, `backend/app/api/routes_connections.py` | لا تعلن Browser Session إنتاجيًا قبل إكمال خدمة loopback الفعلية، Origin+credential، revocation وE2E مع mock. |
| SEC-06 | Medium | userscript الحالي لا يثبت إرسال/استخلاص رد كامل؛ الخادم الصحي يعرض `bridge: ok` كقيمة ثابتة. | `integrations/userscript/nexus_bridge.user.js`, `backend/app/main.py` | عرض capability `partial/not_verified`، إكمال heartbeat/health وربط الحالة الفعلية قبل الاعتماد عليها. |
| SEC-07 | Medium | إعداد Origins الافتراضي للتطوير يتضمن localhost و`mock.local`; لا يوجد نشر CORS/TLS مضبوط أو موثق. | `backend/app/core/config.py`, `vite.config.ts` | إعداد origins صريحة لكل بيئة ومنع wildcard، اختبار CORS/TLS/reverse-proxy قبل الشبكة العامة. |
| SEC-08 | **مغلق في 2026-11-29** (كان Medium) | تدقيق أسرار npm: `npm ci` أبلغ عن 8 vulnerabilities (5 moderate، 1 high، 2 critical). **أُغلق على مرحلتين:** (1) الواجهة الأمامية — `npm audit` تفصيلي وتصنيف الثغرات الثماني بالمصدر ثم ترقية `vite`→`^8.4.0`، `vitest`→`^5.1.2`، `@vitejs/plugin-react`→`^6.3.0`، `react-router-dom`→`^7.18.7` (AATM-7b83080a؛ `docs/DEPENDENCY_AUDIT.md §5`)؛ (2) الخلفية والبوابة — `pip-audit` كشف 7 نتائج في متطلب البناء `setuptools>=68` (المثبَّت 66.1.1)، فرُفع الحد إلى `>=84.1.0`، وأُضيفت بوابة آلية تفشل عند أي ثغرة جديدة (AATM-c8ad7611؛ `docs/DEPENDENCY_AUDIT.md §9`). النتيجة بعد المرحلتين: 0 ثغرات في النظامين. | `bash scripts/dependency-audit.sh` ⇒ `verdict: PASS` (0 critical، 0 high، 0 moderate، 0 low)؛ `npm audit` ⇒ `found 0 vulnerabilities`؛ `pip-audit` على متطلبات `pyproject.toml` ⇒ `No known vulnerabilities found`؛ `pip-audit --local` على `.venv` ⇒ `No known vulnerabilities found` بعد ترقية `setuptools`. | استمرار البوابة الآلية `scripts/dependency_audit.py` (مهمة `dependencies` في CI + `scripts/check.sh audit`): تفشل عند أي ثغرة critical/high جديدة وتكتب سجل التدقيق كأثر. لم يُشغَّل `npm audit fix --force`؛ كل ترقية اختيرت يدويًا على أساس النطاقات المُصلحة والكسر المحتمل. |
| SEC-09 | Low/Medium | لا توجد جهة اتصال/قناة إفصاح خاصة محددة في المستودع، ولا نتيجة pentest/SBOM؛ سياسة هذه المهمة تشرح الإجراء العام فقط. | مراجعة ملفات المشروع؛ `docs/security/SECURITY.md` يحدد توجيهًا عامًا دون اسم/عنوان استجابة | اعتماد قناة إفصاح خاصة باسم مسؤول، SBOM/scanning، وفحص أمني مستقل قبل الإصدار.

### نتائج إيجابية (ضمن حدود الشيفرة التي قُرئت)

- تحقق session token وعضوية المنظمة/الدور في dependency مشتركة، واختبارات تغطي 401/403 وعزل المنظمات.
- Argon2id لكلمات المرور، HMAC session token، تخزين hash للجلسة، وFernet للقيم السرية المحفوظة عبر route الاتصال.
- قرار Tool Gateway يدعم allow/ask/deny مع schema validation وتسجيل audit؛ قيود الأدوات/المضيفين تختبر في suite.
- validator الجسر يقيّد bind إلى loopback، ويقارن Origin وversion ويخزن hash للcredential. userscript يتوقف عند علامات verification ولا يحتوي منطق حل CAPTCHA.
- ملفات `.env` وقواعد البيانات المحلية ضمن ignore؛ لا حاجة لإضافة أسرار حية إلى docs أو tests.

## قرار المراجعة

**غير معتمد للنشر على شبكة عامة** إلى أن تُغلق SEC-01..SEC-07 على الأقل ويُعاد اختبارها. هذه مراجعة توثيقية وليست قبولًا للإصدار. SEC-08 يعتمد على تحليل `npm audit` كامل؛ الرقم هنا مجرد ملخص أداة التثبيت وليس triage للثغرات. لم نعدّل الشيفرة الأمنية ضمن مهمة الوثائق.