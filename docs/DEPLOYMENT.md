# دليل النشر — NEXUS AGENT OS

> **قرار الجاهزية الحالي:** لا توجد بنية نشر إنتاجية معتمدة أو Docker/Compose أو images في هذا المستودع. ما يوجد هو بيئة تطوير محلية وCI تشغل Vite وFastAPI مباشرة. لذلك لا يوجد أمر نشر production آمن يمكن تقديمه على أنه مُسلَّم. هذا الدليل يحدد ما يمكن فعله اليوم، وما يجب إكماله قبل إتاحة الخدمة على شبكة.

## 1. ما هو موجود في خط النشر الحالي

المصدر الموثق هو `.github/workflows/ci.yml`:

- يعمل على `pull_request`، وتغييرات `main` المحددة، و`workflow_dispatch`.
- `validate`: يفحص ملف workflow ووثائق التشغيل والتسليم والوثائق الإلزامية.
- `typecheck`: `npm ci`، `npx tsc --noEmit`، `npm test`، `npm run build` عند وجود مشروع TS.
- `check`: يثبت `.[test]` ثم `bash scripts/check.sh` عند وجوده.
- `e2e`: يهيئ SQLite المؤقتة ويشغل `uvicorn backend.app.main:app` على `127.0.0.1:8000` وVite على `:3000`، ينتظر `/api/health` ثم يشغل Playwright. الاكتشاف الشرطي قد يتخطى الخطوات عندما لا توجد الشرائح.

هذا **خط تحقق CI وليس آلية نشر**: لا يرفع artifact إلى بيئة بعيدة، ولا ينشئ صورة، ولا ينفذ ترقية production، ولا يوفر TLS أو rollback تشغيليًا. نجاح CI على PR يجب التحقق منه على commit الرأس في GitHub؛ لا يكفي أن workflow يحتوي job باسم `e2e`.

## 2. تشغيل محلي متاح (تطوير فقط)

اتبع `docs/INSTALL.md` للتثبيت. الملخص:

```bash
# إعداد قاعدة SQLite ومخططها، من جذر المستودع
.venv/bin/alembic -c backend/alembic.ini upgrade head

# Terminal 1: backend
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: frontend
npm run dev
```

Vite يفتح المنفذ `3000` على `0.0.0.0` للمعاينة المحلية/المعزولة، ويمرر `/api` و`/ws` إلى `API_BASE_URL` (افتراضيًا loopback `127.0.0.1:8000`). لا تعرض backend أو الجسر مباشرة إلى الإنترنت. فحص الصحة: `curl --fail http://127.0.0.1:8000/api/health`.

## 3. أسرار وبيانات

على أي بيئة خارج جهاز تطوير معزول، عيّن على الأقل `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` و`NEXUS_DATABASE_URL` من مدير أسرار/بيئة خارج Git. لا تستخدم القيم الافتراضية المضمنة في `backend/app/core/config.py` ولا قيم CI. احتفظ بمفتاح التشفير نفسه أثناء دورة حياة البيانات؛ تدويره دون ترحيل للأسرار المخزنة قد يجعلها غير قابلة للفك.

قواعد البيانات المحلية (`*.db`, WAL/SHM) مستثناة في `.gitignore`. احتفظ بها على volume/مسار بيانات مناسب عند تشغيل محلي طويل الأمد، وخذ backup واختبر الاستعادة قبل اعتبارها production. لا توجد حاليًا سياسة نسخ احتياطي/استعادة موثقة ومجربة أو storage abstraction مهيأة للنشر.

## 4. متطلبات ما قبل النشر الخارجي (غير منجزة)

لا تنشر هذه الشجرة كما هي قبل إكمال واختبار البنود التالية:

1. إنهاء مراجعة أمنية للتكوين production: TLS أمام الخادم، cookies `Secure`, إعداد CORS/Origin محدد، صلاحيات وقيود الوصول، rate limiting، إدارة/تدوير الأسرار، وسجلات منقحة. cookie helper الحالي يضع `HttpOnly` و`SameSite=Lax` لكنه لا يضع `Secure` صراحةً.
2. توفير عملية جسر فعلية مستقلة/موثقة أو تعطيل وظائف الجسر حتى توفرها. إذا شُغّل الجسر، يظل ربطه على loopback فقط (`127.0.0.1`/`::1`) مع تحقق Origin وcredential؛ لا تضعه خلف منفذ عام.
3. إضافة تكوين نشر مثبت، صور قابلة لإعادة الإنتاج، فحوص صحة، سياسات تخزين دائم، ترحيلات وترقية/تراجع مجرّبة، ومراقبة/سجلات. `docker-compose.yml`, `Dockerfile` وأدلة النشر الحاوي **غير موجودة** في الشجرة الحالية.
4. اختبار الترحيلات على SQLite وPostgreSQL الفارغين، بما فيه `downgrade -1`، واختبار الاستعادة/التراجع في بيئة مطابقة.
5. تشغيل رحلة E2E كاملة على نفس artifact/الإعداد مع متصفحات Playwright، وإثبات نجاحها من check run للرأس المراد نشره.
6. توثيق نطاق الوصول الخارجي، المالك المسؤول، النسخ الاحتياطي، تحديثات الاعتماديات والاستجابة للحوادث.

لا توجد حاليًا خطوات blue/green أو canary، ولا rollback تلقائي، ولا uptime/SLO معلن. لا تستخدم خطة تصميمية مستقبلية كإجراء قابل للتنفيذ.

## 5. قائمة بوابة الإصدار

| البوابة | الدليل المقبول | الحالة في الشجرة الحالية |
|---|---|---|
| CI الأخضر للرأس المراد نشره | check runs من GitHub: `validate`, `typecheck`, `check`, `e2e` | يجب فحصه للـ PR الحالي؛ ليس نتيجة مضمونة من وجود YAML. |
| فحوص Python والواجهة | `bash scripts/check.sh`, `npx tsc --noEmit`, `npm test`, `npm run build` | أوامر موجودة؛ سجل البيئة/النتائج الحالية في `docs/DEVELOPMENT_LOG.md`. |
| إعداد أسرار production | secret manager موثق | غير مُهيأ/Not started. |
| نشر/حاويات قابلة للتكرار | ملفات نشر + smoke test | Not started. |
| PostgreSQL parity/rollback | run حديث على PostgreSQL واختبار downgrade | غير متحقق في CI المعاين. |
| جسر browser محمي | خدمة فعلية وفحوص بروتوكول/Origin/credential | Partial؛ خدمة Python داخل العملية، ولا يوجد مشغل مستقل كامل. |

## 6. التوافق مع المواصفة

`docs/SPEC.md §3.2` يجعل loopback-only bridge، Origin validation، pairing credential، وعدم تسجيل محتوى prompt/response ضوابط إلزامية. تشرح `docs/security/SECURITY.md` الضوابط المنفذة والحدود. لا يغيّر هذا الدليل تلك المتطلبات، ولا يعتبر المواصفات المستقبلية دليلًا على أن التطبيق نشرها بالفعل. سجل الأعمال غير المنجزة في `docs/IMPLEMENTATION_STATUS.md`.