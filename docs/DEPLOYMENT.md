# دليل النشر — NEXUS AGENT OS

> **قرار الجاهزية الحالي (محدَّث في 2026-11-29 مع `AATM-cd55e4a7`):** تسلَّم المستودع كومة حاويات محلية بأمر واحد — `docker-compose.yml` في الجذر مع `infrastructure/docker/backend.Dockerfile` و`infrastructure/docker/frontend.Dockerfile` وقاعدة PostgreSQL 16 وفحوص صحة لكل خدمة (§2.5). هذا **تشغيل محلي بحاويات مُختبَرة في CI**، وليس بنية نشر production معتمدة: Docker/Compose هنا للمحاكاة والتشغيل على جهاز المشغّل فقط، ولا يُنشر بهما على شبكة. لا TLS، ولا سجل صور (registry) وتوقيع، ولا نسخة احتياطية مُجرَّبة، ولا rollback آلي. قبل أي تعريض على شبكة أكمل بوابة §5. المسار المباشر بلا حاويات (§2) ما زال مسار التطوير المرجعي. على أي بيئة خارج جهاز تطوير معزول وفّر `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` و`NEXUS_DATABASE_URL` من مدير أسرار/بيئة خارج Git، ولا تستخدم القيم الافتراضية المضمنة في `backend/app/core/config.py` ولا قيم CI.

## 1. ما هو موجود في خط النشر الحالي

المصدر الموثق هو `.github/workflows/ci.yml`:

- يعمل على `pull_request`، وتغييرات `main` المحددة، و`workflow_dispatch`.
- `validate`: يفحص ملف workflow ووثائق التشغيل والتسليم والوثائق الإلزامية.
- `typecheck`: `npm ci`، `npx tsc --noEmit`، `npm test`، `npm run build` عند وجود مشروع TS.
- `check`: يثبت `.[test]` ثم `bash scripts/check.sh` عند وجوده.
- `e2e`: يهيئ SQLite المؤقتة ويشغل `uvicorn backend.app.main:app` على `127.0.0.1:8000` وVite على `:3000`، ينتظر `/api/health` ثم يشغل Playwright. الاكتشاف الشرطي قد يتخطى الخطوات عندما لا توجد الشرائح.
- `containers`: المهمة الوحيدة التي تملك Docker: تبني الصورتين، وتُشغّل `docker compose config` (تحليل ثابت) قبل أي إقلاع، ثم `docker compose up -d` وتنتظر حالة `healthy` للخدمات الثلاث، وتثبت `/api/health` مباشرة ومن خلال وكيل الواجهة، وتتأكد أن Alembic طُبِّق على PostgreSQL فارغ، ثم تُنزل الكومة.

هذا **خط تحقق CI وليس آلية نشر**: لا يرفع artifact إلى بيئة بعيدة، ولا ينشئ صورة، ولا ينفذ ترقية production، ولا يوفر TLS أو rollback تشغيليًا. نجاح CI على PR يجب التحقق منه على commit الرأس في GitHub؛ لا يكفي أن workflow يحتوي job باسم `e2e`.

## 2. تشغيل محلي مباشر (تطوير فقط، بلا حاويات)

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

## 2.5 تشغيل محلي بالحاويات (backend + frontend + PostgreSQL 16)

الحد الأدنى للتشغيل: Docker Engine مع Compose v2 (`docker compose version`)، ولا يتطلب `node_modules` ولا `.venv` على المضيف — التثبيت يحدث داخل الصورتين من `package-lock.json` و`pyproject.toml`.

**الأمر الواحد بلا إعداد يدوي:** `./scripts/docker-up.sh` يولّد `.env` من `.env.example` بقيم عشوائية قوية (كلمة مرور PostgreSQL ومفتاح JWT ومفتاح Fernet)، ثم يبني الصور ويشغّل الكومة كاملة. للجيل فقط من الملف دون تشغيل: `./scripts/docker-up.sh --init-only`. الخطوات اليدوية أدناه بديل مكافئ لمن يريد ضبط القيم بنفسه، والصور تُبنى أيضًا من جذر المستودع عبر `Dockerfile` (مرآة مطابقة بايتًا لـ`infrastructure/docker/backend.Dockerfile`).

```bash
# 1) ملف البيئة: القيم الثلاث مطلوبة بلا افتراضيات؛ .env مُستثنى في .gitignore و.dockerignore
cp .env.example .env
printf 'POSTGRES_PASSWORD=%s\n'       "$(openssl rand -hex 32)" | tee -a .env >/dev/null
printf 'NEXUS_JWT_SECRET=%s\n'         "$(openssl rand -hex 32)" | tee -a .env >/dev/null
printf 'NEXUS_ENCRYPTION_KEY=%s\n'     "$(python3 -c \
  'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" | tee -a .env >/dev/null
printf 'NEXUS_ALLOWED_ORIGINS=%s\n'    'http://127.0.0.1:3000,http://localhost:3000' | tee -a .env >/dev/null

# 2) تحليل ثابت قبل أي إقلاع (نفس ترتيب مهمة `containers` في CI)
docker compose config --quiet

# 3) بناء وإقلاع
docker compose up -d --build
docker compose ps                       # db + backend + frontend: healthy

# 4) فحوص الصحة
curl -fsS http://127.0.0.1:8000/api/health          # الخلفية + SELECT 1 على PostgreSQL
curl -fsS http://127.0.0.1:3000/ -o /dev/null -w '%{http_code}\n'   # الواجهة المبنيّة
curl -fsS http://127.0.0.1:3000/api/health          # الواجهة -> /api -> الخلفية (مسار نسبي)

# 5) التوقف والتنظيف
docker compose down                     # تُبقي حجم postgres-data
docker compose down -v                  # حذف البيانات (تدميرها يتطلب موافقة المشغّل)
```

**ماذا تُشغَّل بالضبط:**

| الخدمة | الصورة/المنشأ | المنفذ | فحص الصحة |
|---|---|---|---|
| `db` | `postgres:16-alpine` + حجم `postgres-data` | غير منشور (شبكة compose فقط) | `pg_isready -U nexus -d nexus` |
| `backend` | `infrastructure/docker/backend.Dockerfile` (`python:3.12-slim`) | `127.0.0.1:8000 -> 8000` | `GET /api/health` مع تحقق من `status: ok` |
| `frontend` | `infrastructure/docker/frontend.Dockerfile` (`node:20-alpine`، متعدد المراحل) | `127.0.0.1:3000 -> 3000` | `GET /` على الأثر المبنيّ |

الترتيب مُدار بفحوص الصحة لا بـ`sleep`: `backend` تنتظر `service_healthy` لـ`db`، و`frontend` تنتظر `service_healthy` لـ`backend`. مدخل الخلفية `ENTRYPOINT` يطبّق `alembic -c backend/alembic.ini upgrade head` قبل uvicorn؛ لتخطي الترحيل (نسخة قراءة فقط) اضبط `NEXUS_RUN_MIGRATIONS=0`.

**ما ليست عليه هذه الكومة:** خادم الواجهة يُشغَّل بـ`vite preview` على أثر `npm run build` — صالح للمعاينة والمحاكاة، وليس خادم static مُقوَّى (لا TLS، لا ضغط، لا تحديد معدل، لا Head Of Availability caching). النشر العام يحتاج nginx/CDN أمام TLS، وهو غير مسلَّم. لا PostgreSQL إدارة ولا نسخ احتياطي مُجرَّب ولا مراقبة/سجلات مجمَّعة؛ والمنافذ مقفلة على loopback بعزم — لا تفتحها قبل إكمال §5.

**ماذا يثبت CI ولا يثبت محليًا:** بيئة هذا التسليم لا يتوفر فيها Docker، لذلك الفحوص المحلية هنا ثابتة (YAML/عقد في `tests/acceptance/test_container_config.py`) فقط؛ أما البناء والإقلاع وفحوص الصحة فتُنفَّذ في مهمة `containers` من `.github/workflows/ci.yml` — وهي مُثبتة خضراء على رأس هذا الـ PR (بناء الصورتين + `healthy` للخدمات الثلاث + `/api/health` مباشرًا وعبر وكيل الواجهة + PostgreSQL 16.16 بـ23 جدولًا بعد `Running upgrade`). قبل اعتماد نشر حقيقي اقرأ نتيجة المهمة على commit الرأس المطلوب، لا هذا النص.

**لا تُشغَّل الجسر المحلي في حاوية:** `integrations/browser_bridge/protocol.py` يرفض أي رابط غير `127.0.0.1`/`::1`، والجسر يتصل بملف تعريف متصفح حقيقي على المضيف؛ نشره بحاوية بمنفذ منشور يُخالف `docs/SPEC.md §3.2`. لذلك `docker-compose.yml` لا يتضمن خدمة جسر، وتبقى عملية الجسر المستقلة غير موجودة كخدمة (انظر §5 بند 2).

## 3. أسرار وبيانات (نفس القاعدة للمسارين المباشر والحاويات)

على أي بيئة خارج جهاز تطوير معزول، عيّن على الأقل `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` و`NEXUS_DATABASE_URL` من مدير أسرار/بيئة خارج Git. لا تستخدم القيم الافتراضية المضمنة في `backend/app/core/config.py` ولا قيم CI. احتفظ بمفتاح التشفير نفسه أثناء دورة حياة البيانات؛ تدويره دون ترحيل للأسرار المخزنة قد يجعلها غير قابلة للفك.

في وضع الحاويات لا تُكتب أي قيمة سرية في `docker-compose.yml` أو في أي `Dockerfile`: المتغيرات تُقرأ بصيغة `${VAR_NAME:?رسالة}`، فالحذف أو القيمة الفارغة تُفشِل `docker compose config` بدل أن تُشغَّل الكومة بمفتاح تطوير معلَن. ملف `.env` مُستثنى في `.gitignore` و`.dockerignore` معًا، لذلك لا يُلتزم ولا يدخل أي طبقة من الصورة؛ والمتتبع الوحيد هو القالب `.env.example` القيم السرية فيه فارغة بعزم. للمزودين، تُخزَّن المراجع بصيغة `env:VAR_NAME` (فرض `validate_credential_ref` في `backend/app/core/security.py`) ويجب أن تُمرَّر تلك الأسماء إلى حاوية `backend` عبر `environment:` أو `env_file:` — الصورة لا تحملها.

قواعد البيانات المحلية (`*.db`, WAL/SHM) مستثناة في `.gitignore` ولا تُنسَخ إلى الصور (`.dockerignore`). احتفظ بها على volume/مسار بيانات مناسب عند تشغيل محلي طويل الأمد، وخذ backup واختبر الاستعادة قبل اعتبارها production. لا توجد حاليًا سياسة نسخ احتياطي/استعادة موثقة ومجربة أو storage abstraction مهيأة للنشر.

## 4. TLS، الاستمرارية، الترحيلات وفحوص الصحة

هذه إرشادات تخطيط وتشغيل للمشغّل، وليست ادعاءً بأن المستودع يوفّر منصة نشر جاهزة.

### TLS والحدود الشبكية

لا يوجد TLS termination أو reverse proxy مُهيأ في المستودع. عند إعداد بيئة خارجية، ضع نقطة الدخول خلف proxy/load balancer مُدار مع شهادة TLS صالحة وتجديد آلي، واجعل التحويل إلى HTTPS إلزاميًا، ولا تعرض منفذ uvicorn أو جسر المتصفح للعامة. اختبر Origin/CORS وملفات الارتباط بعد إنهاء TLS؛ cookie الجلسة في `backend/app/api/routes_auth.py` يضبط `HttpOnly` و`SameSite=Lax` لكنه **لا يضبط `Secure`**، لذا يلزم تعديل واختبار التطبيق قبل اعتماد جلسات إنتاج عبر HTTPS. لا تعتبر عنوان HTTP المحلي أو إعدادات origins الافتراضية إعدادًا إنتاجيًا.

### الأسرار والإعدادات

وفّر `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` و`NEXUS_DATABASE_URL` عبر مدير أسرار/حقن بيئة خارج Git، بصلاحيات أقل ما يمكن. لا تنسخ قيم workflow أو القيم الافتراضية من `backend/app/core/config.py` إلى بيئة حقيقية، ولا تطبع قيم البيئة في السجلات. عيّن `NEXUS_ALLOWED_ORIGINS` إلى origins الفعلية الموثوقة عند إعداد التطبيق (وفي الحاويات هو الذي يفتح مصافحة `/ws/runs/{id}` من المتصفح: أضِف أصل الوصول العام عند وضع الكومة خلف proxy). ولّد القيم بمدير كلمات مرور أو:

```bash
openssl rand -hex 32                                       # NEXUS_JWT_SECRET
python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'  # NEXUS_ENCRYPTION_KEY
```

في وضع الحاويات تُقرأ هذه الأسماء من `.env`/البيئة بصيغة `${VAR:?…}` ولا تُكتب قيمها في أي ملف متتبَّع. خط CI يحتوي قيمًا مؤقتة لاختبارات runner فقط؛ ليست أسرارًا أو قيم تشغيل قابلة لإعادة الاستخدام. احتفظ بسجل آمن لمالك الأسرار ودورة تدويرها، وخطّط لتدوير مفتاح التشفير بترحيل البيانات المشفرة؛ استبداله مباشرة قد يمنع فك الأسرار المحفوظة.

### البيانات والاستمرارية

التكوين الافتراضي SQLite محلي (`./nexus.db`) وليس سياسة تخزين إنتاجية. في وضع الحاويات تعيش قاعدة البيانات على حجم مُسمًّى `postgres-data` (ومسار `/app/data` لحجم `backend-data` عند تجاوز `NEXUS_DATABASE_URL` إلى SQLite داخل الحاوية)، فالحذف بـ`docker compose down -v` هو محو للبيانات ولا يُنفَّذ دون موافقة المشغّل. لا تزال سياسة النسخ الاحتياطي/الاستعادة غير مُهيأة. عند تشغيل محلي طويل الأمد، ضع قاعدة البيانات وملفات WAL/SHM على مسار دائم مقيد الصلاحيات، وخذ نسخة متسقة وفق آلية SQLite مناسبة، واحفظها مشفرة خارج المضيف. لنشر متعدد المستخدمين تفضّل المواصفة PostgreSQL 16، وقد أضاف `AATM-cd55e4a7` هذا التكوين داخل الشجرة (خدمة `db` في `docker-compose.yml`)؛ إدارته/ترقيته ونسخه الاحتياطية تظل مسؤولية المشغّل. المخطط يُهاجر عليها بـ`alembic upgrade head` في مدخل الخلفية. سجّل RPO/RTO واحتفاظ النسخ، واختبر استعادة فعلية إلى بيئة معزولة قبل الاعتماد؛ وجود backup دون اختبار استعادة لا يثبت قابلية الاستمرارية.

### ترحيل المخطط والتراجع

يقرأ Alembic `NEXUS_DATABASE_URL` من البيئة (`backend/alembic/env.py`). بعد أخذ نسخة احتياطية والتحقق من اتصال قاعدة البيانات، نفّذ من جذر المستودع باستخدام بيئة Python المثبتة:

```bash
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/alembic -c backend/alembic.ini current
```

طُبِّق `upgrade head` على PostgreSQL فارغ فعليًا في مهمة `containers` (تحقق من `Running upgrade` في سجل الحاوية ثم عدّ جداول `public` عبر `psql`)، بينما `downgrade -1` على PostgreSQL ما زال غير مُنفَّذ في أي مكان، ولا فحص توافق تلقائي للترحيلات بين SQLite وPostgreSQL. اختبر كل ترحيل على نسخة مماثلة لبيانات الهدف؛ وتراجع Alembic ذو معنى فقط إذا كان آخر ترحيل يدعم downgrade ولم تُكتب بيانات تعتمد على المخطط الجديد:

```bash
.venv/bin/alembic -c backend/alembic.ini downgrade -1
.venv/bin/alembic -c backend/alembic.ini upgrade head
```

تحقق من وجود النسخة الاحتياطية وقابليتها للاستعادة قبل أي downgrade. التراجع ليس بديلًا عن استعادة البيانات، وقد لا يعكس فقد البيانات؛ لا تشغّل الأمر إنتاجيًا دون خطة تغيير وموافقة المشغل.

### فحص الصحة

يعرض backend `GET /api/health` في `backend/app/main.py`، وينفذ `SELECT 1` على قاعدة البيانات قبل الاستجابة، ثم يعيد حالة `status` و`database` و`bridge` و`emergency_stop`. استخدمه لفحص التطبيق وقاعدة البيانات، مثلًا محليًا:

```bash
curl --fail http://127.0.0.1:8000/api/health
```

هذا endpoint لا يثبت صحة كل worker أو اتصال خارجي. في وضع الحاويات يوجد فحص صحة لكل خدمة: `HEALTHCHECK` في الصورتين وفحوص `healthcheck:` في `docker-compose.yml` (`pg_isready` لـ`db`)، فتظهر النتيجة في `docker compose ps` وتُستعمَل لبوابة الترتيب قبل الإقلاع. لا توجّه فحصًا عامًا إلى المنفذ الداخلي؛ اربطه بفحص داخلي محدود، وراقب السجلات المنقحة والتنبيهات من خارج التطبيق عند إعداد الخدمة.

## 5. متطلبات ما قبل النشر الخارجي (غير منجزة)

لا تنشر هذه الشجرة كما هي قبل إكمال واختبار البنود التالية:

1. إنهاء مراجعة أمنية للتكوين production: TLS أمام الخادم، cookies `Secure`, إعداد CORS/Origin محدد، صلاحيات وقيود الوصول، rate limiting، إدارة/تدوير الأسرار، وسجلات منقحة. cookie helper الحالي يضع `HttpOnly` و`SameSite=Lax` لكنه لا يضع `Secure` صراحةً.
2. توفير عملية جسر فعلية مستقلة/موثقة أو تعطيل وظائف الجسر حتى توفرها. إذا شُغّل الجسر، يظل ربطه على loopback فقط (`127.0.0.1`/`::1`) مع تحقق Origin وcredential؛ لا تضعه خلف منفذ عام.
3. إكمال ما تبقّى من تكوين النشر: صور مُوقَّعة في سجل صور مُدار (الصور الحالية تُبنى محليًا وتُوسم بـ`${NEXUS_IMAGE_TAG:-local}` بلا توقيع ولا دفع إلى سجل بعيد)، وسياسة تخزين دائم/نسخ احتياطي مُجرَّبة، ومراقبة/سجلات مجمَّعة، وTLS أمام الكومة. الملفات نفسها **مُسلَّمة**: `docker-compose.yml`، `infrastructure/docker/backend.Dockerfile`، `infrastructure/docker/frontend.Dockerfile`، `infrastructure/docker/backend-entrypoint.sh`، `.dockerignore`، `.env.example`، مع فحوص `tests/acceptance/test_container_config.py` ومهمة `containers` في CI.
4. اختبار `downgrade -1` على PostgreSQL واختبار الاستعادة/التراجع في بيئة مطابقة: تطبيق `upgrade head` على PostgreSQL فارغ مُتحقَّق منه في CI (مهمة `containers`) وعلى SQLite في `bash scripts/check.sh`، أما التراجع وغيره فغير مُنفَّذ.
5. تشغيل رحلة E2E كاملة على نفس artifact/الإعداد مع متصفحات Playwright، وإثبات نجاحها من check run للرأس المراد نشره.
6. توثيق نطاق الوصول الخارجي، المالك المسؤول، النسخ الاحتياطي، تحديثات الاعتماديات والاستجابة للحوادث.

لا توجد حاليًا خطوات blue/green أو canary، ولا rollback تلقائي، ولا uptime/SLO معلن. لا تستخدم خطة تصميمية مستقبلية كإجراء قابل للتنفيذ.

## 5. قائمة بوابة الإصدار

| البوابة | الدليل المقبول | الحالة في الشجرة الحالية |
|---|---|---|
| CI الأخضر للرأس المراد نشره | check runs من GitHub: `validate`, `typecheck`, `check`, `e2e`, `containers` | يجب فحصه للـ PR الحالي؛ ليس نتيجة مضمونة من وجود YAML. |
| فحوص Python والواجهة | `bash scripts/check.sh`, `npx tsc --noEmit`, `npm test`, `npm run build` | أوامر موجودة؛ سجل البيئة/النتائج الحالية في `docs/DEVELOPMENT_LOG.md`. |
| إعداد أسرار production | secret manager موثق | غير مُهيأ/Not started. |
| نشر/حاويات قابلة للتكرار | ملفات نشر + smoke test | Partial — ملفات الحاويات (§2.5) وإقلاع مُتحقَّق منه في مهمة `containers`؛ تبقى registry/توقيع وTLS والنسخ الاحتياطي غير مُسلَّمة. |
| PostgreSQL parity/rollback | run حديث على PostgreSQL واختبار downgrade | `upgrade head` على PostgreSQL الفارغ مُتحقَّق في مهمة `containers`؛ `downgrade -1` غير مُنفَّذ. |
| جسر browser محمي | خدمة فعلية وفحوص بروتوكول/Origin/credential | Partial؛ خدمة Python داخل العملية، ولا يوجد مشغل مستقل كامل. |

## 6. التوافق مع المواصفة

`docs/SPEC.md §3.2` يجعل loopback-only bridge، Origin validation، pairing credential، وعدم تسجيل محتوى prompt/response ضوابط إلزامية. تشرح `docs/security/SECURITY.md` الضوابط المنفذة والحدود. لا يغيّر هذا الدليل تلك المتطلبات، ولا يعتبر المواصفات المستقبلية دليلًا على أن التطبيق نشرها بالفعل. سجل الأعمال غير المنجزة في `docs/IMPLEMENTATION_STATUS.md`.

**توافق تكوين الحاويات مع `docs/SPEC.md §10`:** التخطيط المستهدف يذكر `docker-compose.yml` في الجذر و`infrastructure/docker/` — مُسلَّمان بهذه الأسماء والمواقع. **ومع `docs/SPEC.md §6` الطور 5:** ما سُلِّم هو عناصر تشغيل الحاويات للكومة (صور، compose، فحوص صحة، دليل تشغيل) وهو ما كان يعطّل إيقاع هذا الطور؛ أما بيئة العزل Docker-based للوكلاء بحدود CPU/ذاكرة/شبكة فما زالت غير مُنفَّذة، وتُبلَّغ كـ**blocked** حيث لا Docker على المُضيف ولا تُزيَّف (`docs/SPEC.md §6 Phase 5 DoD`). لا تدّعي أن الطور 5 مكتمل.