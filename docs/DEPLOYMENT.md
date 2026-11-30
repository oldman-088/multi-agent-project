# دليل النشر — NEXUS AGENT OS

> **قرار الجاهزية الحالي (محدَّث في 2026-11-30 مع `AATM-12b3782b`):** تسلَّم المستودع كومة حاويات محلية بأمر واحد — `docker-compose.yml` في الجذر مع `infrastructure/docker/backend.Dockerfile` و`infrastructure/docker/frontend.Dockerfile` وقاعدة PostgreSQL 16 وفحوص صحة لكل خدمة (§2.5)، وأضيف في هذه المهمة قسم **النشر الموثوق للإنتاج** (§5) الذي يوثّق الإجراء الفعلي لـ TLS وإدارة الأسرار واستمرارية البيانات وترقية/إرجاع الهجرات وفحوص الصحة، ويختبر مسار الترقية/الإرجاع فعليًا (§5.5). وفي مهمة `AATM-12b3782b` (2026-11-30) نُفِّذت على PostgreSQL 16.2 حقيقي دورة نسخ احتياطي/استعادة فعلية بأدوات `pg_dump`/`pg_restore` (§5.4)، وترقية قاعدة تحتوي بيانات فعلية إلى الرأس الحالي (§5.5)، وتجربة TLS أمام الخلفية (§5.2)، وكلها مُغطاة آليًا في `tests/test_postgres_deployment.py` ضمن `bash scripts/check.sh` (عند ضبط `NEXUS_TEST_POSTGRES_URL`). هذا **تشغيل محلي بحاويات مُختبَرة في CI**، وليس بنية نشر production معتمدة: Docker/Compose هنا للمحاكاة والتشغيل على جهاز المشغّل فقط، ولا يُنشر بهما على شبكة. لا TLS داخل الشجرة، ولا سجل صور (registry) وتوقيع، ولا نسخ احتياطية آلية، ولا rollback آلي؛ §5 يوثّق كيف يُبنى الإجراء على هذه القاعدة مع تسجيل ما تم اختباره وما لم يُختبر. قبل أي تعريض على شبكة أكمل بوابة §6. المسار المباشر بلا حاويات (§2) ما زال مسار التطوير المرجعي. على أي بيئة خارج جهاز تطوير معزول وفّر `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` و`NEXUS_DATABASE_URL` من مدير أسرار/بيئة خارج Git، ولا تستخدم القيم_افتراضية المضمنة في `backend/app/core/config.py` ولا قيم CI.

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

**ما ليست عليه هذه الكومة:** خادم الواجهة يُشغَّل بـ`vite preview` على أثر `npm run build` — صالح للمعاينة والمحاكاة، وليس خادم static مُقوَّى (لا TLS، لا ضغط، لا تحديد معدل، لا Head Of Availability caching). النشر العام يحتاج nginx/CDN أمام TLS، وهو غير مسلَّم. لا PostgreSQL إدارة ولا مراقبة/سجلات مجمَّعة؛ والمنافذ مقفلة على loopback بعزم — لا تفتحها قبل إكمال §6. إجراء النسخ/الاستعادة اليدوي موثَّق ومُختبَر على PostgreSQL 16.2 (§5.4)، لكن النسخ الاحتياطي الآلي غير مسلَّم.

**ماذا يثبت CI ولا يثبت محليًا:** بيئة هذا التسليم لا يتوفر فيها Docker، لذلك الفحوص المحلية هنا ثابتة (YAML/عقد في `tests/acceptance/test_container_config.py`) فقط؛ أما البناء والإقلاع وفحوص الصحة فتُنفَّذ في مهمة `containers` من `.github/workflows/ci.yml` — وهي مُثبتة خضراء على رأس هذا الـ PR (بناء الصورتين + `healthy` للخدمات الثلاث + `/api/health` مباشرًا وعبر وكيل الواجهة + PostgreSQL 16.16 بـ23 جدولًا بعد `Running upgrade`). قبل اعتماد نشر حقيقي اقرأ نتيجة المهمة على commit الرأس المطلوب، لا هذا النص.

**لا تُشغَّل الجسر المحلي في حاوية:** `integrations/browser_bridge/protocol.py` يرفض أي رابط غير `127.0.0.1`/`::1`، والجسر يتصل بملف تعريف متصفح حقيقي على المضيف؛ نشره بحاوية بمنفذ منشور يُخالف `docs/SPEC.md §3.2`. لذلك `docker-compose.yml` لا يتضمن خدمة جسر، وتبقى عملية الجسر المستقلة غير موجودة كخدمة (انظر §6 بند 2).

## 3. أسرار وبيانات (نفس القاعدة للمسارين المباشر والحاويات)

على أي بيئة خارج جهاز تطوير معزول، عيّن على الأقل `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` و`NEXUS_DATABASE_URL` من مدير أسرار/بيئة خارج Git. لا تستخدم القيم الافتراضية المضمنة في `backend/app/core/config.py` ولا قيم CI. احتفظ بمفتاح التشفير نفسه أثناء دورة حياة البيانات؛ تدويره دون ترحيل للأسرار المخزنة قد يجعلها غير قابلة للفك.

في وضع الحاويات لا تُكتب أي قيمة سرية في `docker-compose.yml` أو في أي `Dockerfile`: المتغيرات تُقرأ بصيغة `${VAR_NAME:?رسالة}`، فالحذف أو القيمة الفارغة تُفشِل `docker compose config` بدل أن تُشغَّل الكومة بمفتاح تطوير معلَن. ملف `.env` مُستثنى في `.gitignore` و`.dockerignore` معًا، لذلك لا يُلتزم ولا يدخل أي طبقة من الصورة؛ والمتتبع الوحيد هو القالب `.env.example` القيم السرية فيه فارغة بعزم. للمزودين، تُخزَّن المراجع بصيغة `env:VAR_NAME` (فرض `validate_credential_ref` في `backend/app/core/security.py`) ويجب أن تُمرَّر تلك الأسماء إلى حاوية `backend` عبر `environment:` أو `env_file:` — الصورة لا تحملها.

قواعد البيانات المحلية (`*.db`, WAL/SHM) مستثناة في `.gitignore` ولا تُنسَخ إلى الصور (`.dockerignore`). احتفظ بها على volume/مسار بيانات مناسب عند تشغيل محلي طويل الأمد، وخذ backup واختبر الاستعادة قبل اعتبارها production. إجراء النسخ/الاستعادة اليدوي موثَّق ومُختبَر (§5.4)، لكن لا توجد حاليًا سياسة نسخ احتياطي آلية أو storage abstraction مهيأة للنشر.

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

التكوين الافتراضي SQLite محلي (`./nexus.db`) وليس سياسة تخزين إنتاجية. في وضع الحاويات تعيش قاعدة البيانات على حجم مُسمًّى `postgres-data` (ومسار `/app/data` لحجم `backend-data` عند تجاوز `NEXUS_DATABASE_URL` إلى SQLite داخل الحاوية)، فالحذف بـ`docker compose down -v` هو محو للبيانات ولا يُنفَّذ دون موافقة المشغّل. لا تزال سياسة النسخ الاحتياطي الآلية غير مُهيأة؛ الإجراء اليدوي موثَّق ومُختبَر في §5.4. عند تشغيل محلي طويل الأمد، ضع قاعدة البيانات وملفات WAL/SHM على مسار دائم مقيد الصلاحيات، وخذ نسخة متسقة وفق آلية SQLite مناسبة، واحفظها مشفرة خارج المضيف. لنشر متعدد المستخدمين تفضّل المواصفة PostgreSQL 16، وقد أضاف `AATM-cd55e4a7` هذا التكوين داخل الشجرة (خدمة `db` في `docker-compose.yml`)؛ إدارته/ترقيته ونسخه الاحتياطية تظل مسؤولية المشغّل. المخطط يُهاجر عليها بـ`alembic upgrade head` في مدخل الخلفية. سجّل RPO/RTO واحتفاظ النسخ، واختبر استعادة فعلية إلى بيئة معزولة قبل الاعتماد؛ وجود backup دون اختبار استعادة لا يثبت قابلية الاستمرارية.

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

## 5. النشر الموثوق للإنتاج (الإجراء المُوثَّق والمختبَر)

هذا القسم هو **الإجراء الفعلي للنشر الخارجي الموثوق**: يأخذ كومة الحاويات الحالية (§2.5) ويضعها خلف نقطة دخول تُنهي TLS، مع أسرار تُدار خارج Git، واستمرارية بيانات مُخطَّط لها، وترحيلات بترقية وإرجاع مُوثَّقين، وفحوص صحة معلّنة. كل خطوة أدناه مُطابقة لإعدادات الحاويات الحالية (`docker-compose.yml`، `infrastructure/docker/backend.Dockerfile`، `infrastructure/docker/frontend.Dockerfile`، `.env.example`) ولا يغيّر هذا القسم واجهات API. ما يزال §6 (بوابة ما قبل النشر) هو الفاصل النهائي: هذا القسم يوثّق الإجراء ويختبر ما يمكن اختباره، وليس شهادة أن البنية جاهزة للإنتاج. التحقق الفعلي الأحدث (2026-11-30) مُغطى آليًا في `tests/test_postgres_deployment.py` ضمن `bash scripts/check.sh` (عند ضبط `NEXUS_TEST_POSTGRES_URL`)، ونتائجه مسجَّلة في §5.2 و§5.4 و§5.5.

### 5.1 ما توفّره الشجرة وما لا توفّره

| العنصر | الحالة في الشجرة الحالية | المرجع |
|---|---|---|
| كومة حاويات قابلة للتكرار | ✅ مُسلَّمة: `db` (PostgreSQL 16) + `backend` + `frontend`، بفحوص صحة وهرمية مُعطَّلة بفحوص الصحة | §2.5 |
| TLS termination | ❌ غير موجود داخل الشجرة: يُنهى في وكيل/CDN خارجي؛ مسار TLS مُختبَر (§5.2) | §5.2 |
| إدارة الأسرار | ⚠️ مُسلَّمة جزئيًا: حماية `${VAR:?…}`، قالب `.env.example`، ومرجع `env:VAR_NAME`؛ مدير الأسرار الخارجي مسؤولية المشغّل | §5.3 |
| استمرارية البيانات | ✅ حجم مُسمًّى `postgres-data` مُسلَّم؛ إجراء نسخ/استعادة موثَّق ومُختبَر (§5.4)؛ النسخ الاحتياطي الآلي غير مسلَّم | §5.4 |
| ترقية/إرجاع الهجرات | ✅ مُوثَّق ومُختبَر، بما فيه ترقية قاعدة تحتوي بيانات فعلية (§5.5): `alembic upgrade head` في مدخل الخلفية، وإرجاع موثَّق بـ `downgrade -1`/`downgrade base`، ووسم الصورة | §5.5 |
| فحوص الصحة | ✅ مُسلَّمة: `GET /api/health` + `HEALTHCHECK` لكل خدمة + ترتيب مشروط بفحوص الصحة | §5.6 |
| سجل صور (registry) وتوقيع، مراقبة مجمَّعة، blue/green، rollback آلي | ❌ غير مسلَّمة: يوفرها المشغّل أو تُسلَّم لاحقًا | §6 |

### 5.2 TLS وحدود الشبكة

لا يوجد TLS termination أو reverse proxy مُهيأ داخل الشجرة: `vite preview` و uvicorn يخدمان HTTP فقط. لنشر موثوق:

1. ضع الكومة خلف proxy/CDN مُدار (nginx أو CDN) **يُنهي TLS** بشهادة صالحة وتجديد آلي، واجعل التحويل من HTTP إلى HTTPS إلزاميًا (وأضف HSTS عند القدرة). لا تعرض منفذي `8000`/`3000` للعامة: `docker-compose.yml` ينشرهما على `127.0.0.1` بعزم، وهذا هو الموقف الصحيح حتى خلف الوكيل — الوكيل وحده هو الوجه العام.
2. داخل الكومة يربط uvicorn و `vite preview` على `0.0.0.0` (ضروري لتمرير الشبكة الداخلي بين الحاويات)، بينما يبقى المنفذ المنشور على loopback. لا تغيّر هذا التقسيم لنشر العام.
3. بعد إنهاء TLS، **حدّث `NEXUS_ALLOWED_ORIGINS` لتضم الأصل العام الجديد** (القائمة لا تُشتق تلقائيًا من `Host`): بدون الأصل الصحيح يُرفَض Upgrade WebSocket `/ws/runs/{id}` من المتصفح ويفشل مصافحة الجسر.
4. cookie الجلسة في `backend/app/api/routes_auth.py` يضبط `HttpOnly` و`SameSite=Lax` لكنه **لا يضبط `Secure`**. قبل اعتماد جلسات إنتاج عبر HTTPS يجب تعديل التطبيق (ضبط `Secure`) واختباره على HTTPS حقيقي؛ وجود الوكيل وحده لا يكفي. هذا قيد تطبيقي موثَّق، وليس خاصية مسلَّمة.
5. الجسر المحلي للمتصفح يبقى على `127.0.0.1`/`::1` حصرًا (`docs/SPEC.md §3.2`)، ولا يُنشر كحاوية ولا يخضع لهذا القسم.

**ما تم اختباره فعليًا (2026-11-30، `tests/test_postgres_deployment.py`):** شُغِّلت الخلفية نفسها خلف TLS حقيقي — شهادة ذاتية التوقيع مولَّدة في الاختبار، وuvicorn بـ`--ssl-certfile`/`--ssl-keyfile` على منفذ loopback عابر — ثم جُلب `GET /api/health` عبر HTTPS: ردّ `200` مع `status: ok` و`database: ok` (أي `SELECT 1` نُفِّذ عبر TLS)، وتفاوضت المصافحة على TLSv1.3، وقُدِّمت شهادة نظير، بينما رفض المنفذ نفسه الطلبات العادية (HTTP) — أي أن المنفذ TLS-only كما يتطلب النشر خلف وكيل. الشكل الثابت المُثبَّت في الاختبار نفسه: `docker-compose.yml` ينشر `127.0.0.1:8000:8000` و`127.0.0.1:3000:3000` فقط ولا ينشر `db`، و`infrastructure/docker/backend.Dockerfile` يربط uvicorn على `0.0.0.0:8000` داخل الحاوية و`infrastructure/docker/frontend.Dockerfile` على `0.0.0.0:3000`، و`.env.example` يوثّق `NEXUS_ALLOWED_ORIGINS` (ويقبل أصل HTTPS عند ضبطه)، وفجوة `Secure` في cookie ما زالت مثبتة كما هي. **ما لم يُختبر:** إنهاء TLS في وكيل nginx/CDN أمام الكومة الكاملة — لا Docker في بيئة التحقق، فالوكيل الخارجي ما زال مسؤولية المشغّل، والاختبار أعلاه يثبت مسار TLS للخلفية لا الوكيل نفسه.

### 5.3 إدارة الأسرار

الحماية المُسلَّمة في الشجرة: `POSTGRES_PASSWORD` و`NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` تُقرأ في `docker-compose.yml` بصيغة `${VAR:?…}`، فغياب أي منها (أو قيمته الفارغة) **يُفشل `docker compose config`** بدل تشغيل الكومة بمفاتيح تطوير معلَنة. في النشر الخارجي:

1. وفّر الثلاثة — و`NEXUS_DATABASE_URL` عند الاقتضاء — من **مدير أسرار/بيئة خارج Git**، بصلاحيات أقل ما يمكن. لا تنسخ قيم workflow (قيم runner مؤقتة) ولا القيم_افتراضية في `backend/app/core/config.py`، ولا تطبع قيم البيئة في السجلات.
2. `.env` مُستثنى في `.gitignore` و`.dockerignore` معًا: لا يُلتزم ولا يدخل أي طبقة من الصورة. القالب `.env.example` هو المتتبع الوحيد، وقيم السرية فيه فارغة بعزم. للمسار بلا إعداد يدوي، `./scripts/docker-up.sh` يولد `.env` بقيم عشوائية قوية.
3. للمزودين، تُخزَّن المراجع بصيغة `env:VAR_NAME` (فرض `validate_credential_ref` في `backend/app/core/security.py`) وتمرَّر إلى حاوية `backend` عبر `environment:` أو `env_file:` — الصورة لا تحملها.
4. **التدوير:** احتفظ بمفتاح التشفير (`NEXUS_ENCRYPTION_KEY`) ثابتًا ما دامت الأسرار المشفرة تُقرأ؛ تدويره يتطلّب ترحيل إعادة تشفير البيانات المخزنة، واستبدال المفتاح مباشرة قد يجعلها غير قابلة للفك. `NEXUS_JWT_SECRET` يمكن تدويره مع إلغاء الجلسات الحالية. سجّل مالكي الأسرار وتدويرها.
5. **وسم الصور:** `.env.example` يُعرِّف `NEXUS_IMAGE_TAG`؛ اسمه كل نشر بالوسم (commit SHA أو رقم إصدار). الإرجاع يعيد الإقلاع بالوسم السابق للصورة (§5.5).

### 5.4 استمرارية البيانات

في وضع الحاويات تعيش قاعدة البيانات على حجم مُسمًّى `postgres-data` (وحجم `backend-data` لمسار SQLite داخل الحاوية عند تجاوز `NEXUS_DATABASE_URL`)، و`docker compose down` يُبقي الأحجم، بينما `docker compose down -v` **يمحوها** — لا تُنفَّذ دون موافقة المشغّل. لا توجد سياسة نسخ احتياطي/استعادة آلية مسلَّمة؛ الإجراء الموثوق أدناه للمشغّل:

```bash
# النسخ الاحتياطي (إجراء موثَّق، غير آلي): نسخة متسقة بتنسيق pg_custom
docker compose exec -T db pg_dump -U nexus -Fc nexus > "nexus-$(date +%F).dump"
# احفظ الملف مشفرًا خارج المضيف، وسجّل RPO/RTO واحتفاظ النسخ

# الاستعادة (إجراء موثَّق): إلى قاعدة فارغة على حجم جديد
docker compose exec -T db createdb -U nexus nexus_restored
pg_restore -U nexus -d nexus_restored "nexus-$(date +%F).dump"
```

**اختبر الاستعادة فعليًا إلى بيئة معزولة قبل الاعتماد**: وجود نسخة احتياطية دون اختبار استعادة لا يثبت الاستمرارية. التكوين الافتراضي SQLite المحلي (`./nexus.db`، WAL/SHM) ليس سياسة تخزين إنتاجية؛ احتفظ بالملف على مسار دائم مقيد الصلاحيات وخذ نسخة متسقة وفق آلية SQLite مناسبة.

**ما تم اختباره فعليًا (2026-11-30، `tests/test_postgres_deployment.py` عند ضبط `NEXUS_TEST_POSTGRES_URL`):** نُفِّذت الدورة نفسها على PostgreSQL 16.2 حقيقي (الإصدار الذي يثبّته `SHOW server_version`، وهو عائلة 16 التي يثبّتها `docker-compose.yml` كـ`postgres:16-alpine`): هُوجِرَت قاعدة فارغة إلى الرأس، وأُدخلت بيانات فعلية (منظمة ومستخدم وعضوية وأداة)، ثم `pg_dump -Fc` أنتج أرشيفًا غير فارغ (52,027 بايت في التشغيل المرجعي)، و`pg_restore` إلى قاعدة فارغة جديدة نجح (رمز خروج 0) وأعاد كل الصفوف (منظمة 1، مستخدم 1، عضوية 1، أداة 1) مع المراجعة `0001_initial_schema` كما هي، وتطابقت الصفوف المحددة (slug المنظمة وبريد المستخدم) بعد الاستعادة. الاختبار يُنشئ قاعدتي `nexus_deploy_*` عابرتين ويسقطهما، ولا يلمس قاعدة `NEXUS_TEST_POSTGRES_URL` نفسها، ويتخطّى بسبب مُسجَّل عند غياب المتغير أو أدوات `pg_dump`/`pg_restore` — لا بنجاح مزيّف. ورُصد فعليًا (CI، 2026-11-30) فشل إصدار أداة لا فقدان بيانات: `pg_dump` أحدث من الخادم (مثل 17+ أمام PostgreSQL 16) يكتب في مقدمة الأرشيف `SET transaction_timeout = 0;` — وهو إعداد لا تعرفه PostgreSQL 16 — فتفشل الاستعادة بـ`ERROR: unrecognized configuration parameter "transaction_timeout"` قبل لمس أي صف؛ لذلك تُشغَّل الأدوات من داخل حاوية `db` حيث يطابق إصدار الخادم، و`tests/test_postgres_deployment.py` يفرض تطابق الإصدار الرئيسي (major) صراحةً ويفشل برسالة إرشادية عند عدم التطابق. **ما لم يُختبر:** تنفيذ `docker compose exec ... pg_dump` داخل حاوية `db` نفسها — لا Docker في بيئة التحقق؛ الأوامر أعلاه هي نفسها التي يقرأها الاختبار مباشرة على الخادم، وتُثبَت في CI عندما تتوفر أدوات العميل.

### 5.5 ترقية الهجرات والإرجاع

**الترقية (الإجراء الموثوق):** تُطبَّق الهجرة تلقائيًا في مدخل الخلفية: `infrastructure/docker/backend-entrypoint.sh` ينفّذ `alembic -c backend/alembic.ini upgrade head` قبل `exec` uvicorn، وفيه `set -eu` — فشل الترحيل يُوقف الإقلاع بدل تشغيل تطبيق ضد مخطط ينقصه. خطوات الترقية:

```bash
# 1) اختبر الترحيل أولًا على نسخة مماثلة لبيانات الهدف (§5.4)
# 2) ارفع صورة موسومة: احفظ الوسم السابق، ثم ارفع الكومة بالصورة الجديدة
docker compose up -d --build
# 3) التحقّق بعد الترقية
curl --fail http://127.0.0.1:8000/api/health   # عبر الوكيل في النشر: https://<المضيف>/api/health
docker compose ps                              # db + backend + frontend: healthy
```

للنسخ القراءة/الاكتفاء-القراءة: `NEXUS_RUN_MIGRATIONS=0` يتخطى الترحيل (موثَّق في المدخل ومُتحقق منه في مهمة `containers` من CI).

**الإرجاع — مستويان:**

1. **إرجاع التطبيق (الوسم):** أعِد الإقلاع بالصورة السابقة: احفظ الوسم السابق للرأس (القيمة المسجَّلة في `.env.example` تحت `NEXUS_IMAGE_TAG`)، ثم أعِد تشغيل الكومة بالوسم السابق. لا يحتاج إلى هجرة عكسية، وهو المستوى المُفضَّل عادةً.
2. **إرجاع المخطط:** `alembic downgrade -1` (خطوة واحدة) أو `downgrade base` (كل التطبيق):

```bash
.venv/bin/alembic -c backend/alembic.ini downgrade -1
.venv/bin/alembic -c backend/alembic.ini upgrade head
```

التراجع ذي معنى فقط إذا كان الترحيل الأخير يدعم downgrade ولم تُكتب بيانات تعتمد على المخطط الجديد. **تحقق من وجود النسخة الاحتياطية وقابليتها للاستعادة قبل أي downgrade**: التراجع ليس بديلًا عن استعادة البيانات، وقد لا يعكس فقد البيانات؛ لا تشغّل الأمر إنتاجيًا دون خطة تغيير وموافقة المشغل.

**ما تم اختباره فعليًا (دليل، لا ادعاء):**

- **SQLite (التكوين الافتراضي المحلي):** نُفِّذت دورة `upgrade head → downgrade base → upgrade head` على قاعدة مؤقتة في هذا التسليم (2026-11-30): بعد `upgrade head` يكون الإصدار عند الرأس مع الجداول الكاملة، وبعد `downgrade base` يبقى `alembic_version` فقط، وبعد `upgrade head` الثاني تعود الجداول (23 جدولًا). تُكرَّر هذه الدورة آليًا في `tests/test_deployment_upgrade_rollback.py` ضمن بوابة `scripts/check.sh` (وهي تغطي أيضًا الصيغة `downgrade -1` ذات الخطوة الواحدة).
- **PostgreSQL 16:** تُنفَّذ الدورة نفسها (`upgrade head → downgrade base → upgrade head`) في `tests/test_postgres_parity.py` ضمن مهمة `check` في CI عند ضبط `NEXUS_TEST_POSTGRES_URL`؛ بدون المتغير تُتخطّى الفحوص بمعدل مسجل، لا بنجاح مزيّف.
- **ترقية قاعدة تحتوي بيانات فعلية (2026-11-30، `tests/test_postgres_deployment.py`):** على PostgreSQL 16.2، بعد الاستعادة من أرشيف `pg_dump` (§5.4) نُفِّذ `alembic upgrade head` على القاعدة المستعادة التي تحمل صفوفًا كتبها الإصدار السابق: نجح (رمز خروج 0)، وبقي `alembic current` عند الرأس `0001_initial_schema (head)`، وبقيت كل الصفوف كما هي. وأُعيد تشغيل `upgrade head` على قاعدة مُهاجَرة مُملوءة (كما يفعل المدخل عند كل إقلاع): كان no-op حافظ على البيانات. الهجرة الوحيدة في الشجرة هي `0001_initial_schema`، فـ«الإصدار السابق» هنا هو القاعدة المستعادة/المُملوءة قبل الترقية، والترقية إلى الرأس الحالي هي ما ثُبِّت.
- **ما لم يُختبر هنا:** الإرجاع عبر وسم الصورة (إعادة الإقلاع بالوسم السابق) — لا Docker في بيئة هذا التسليم؛ هو موثَّق أعلاه ويُختبر عند توفر بيئة الحاويات (مهمة `containers` في CI تثبت الإقلاع والفحوص، لكن لا تثبت الإرجاع بالوسوم).

### 5.6 فحوص الصحة

- **الخلفية:** `GET /api/health` (`backend/app/main.py`) يُجري `SELECT 1` على قاعدة البيانات ثم يعيد `status` و`database` و`bridge` و`emergency_stop`. استخدمه للتحقق من التطبيق وقاعدة البيانات معًا:

```bash
curl --fail http://127.0.0.1:8000/api/health   # في النشر: عبر الوكيل على https://<المضيف>/api/health
```

- **الحاويات:** `HEALTHCHECK` في كلتا الصورتين وفحوص `healthcheck:` في `docker-compose.yml` (`pg_isready -U nexus -d nexus` لـ`db`)، والترتيب بين الخدمات مشروط بـ`service_healthy` لا بـ`sleep`. تظهر النتيجة في `docker compose ps` وتستعملها بوابة الترتيب قبل الإقلاع.
- **المراقبة:** فحص الصحة لا يثبت صحة كل worker أو الاتصالات الخارجية؛ راقب السجلات المنقحة والتنبيهات من خارج التطبيق. لا توجد مراقبة مجمَّعة أو uptime/SLO معلن مسلَّم — هذا من مسؤوليات المشغّل عند النشر الخارجي. لا توجّه فحصًا عامًا إلى المنفذ الداخلي؛ اربطه بفحص داخلي محدود.

## 6. متطلبات ما قبل النشر الخارجي (غير منجزة)

لا تنشر هذه الشجرة كما هي قبل إكمال واختبار البنود التالية:

1. إنهاء مراجعة أمنية للتكوين production: TLS أمام الخادم، cookies `Secure`, إعداد CORS/Origin محدد، صلاحيات وقيود الوصول، rate limiting، إدارة/تدوير الأسرار، وسجلات منقحة. cookie helper الحالي يضع `HttpOnly` و`SameSite=Lax` لكنه لا يضع `Secure` صراحةً.
2. توفير عملية جسر فعلية مستقلة/موثقة أو تعطيل وظائف الجسر حتى توفرها. إذا شُغّل الجسر، يظل ربطه على loopback فقط (`127.0.0.1`/`::1`) مع تحقق Origin وcredential؛ لا تضعه خلف منفذ عام.
3. إكمال ما تبقّى من تكوين النشر: صور مُوقَّعة في سجل صور مُدار (الصور الحالية تُبنى محليًا وتُوسم بـ`${NEXUS_IMAGE_TAG:-local}` بلا توقيع ولا دفع إلى سجل بعيد)، وسياسة تخزين دائم/نسخ احتياطي آلية، ومراقبة/سجلات مجمَّعة، ووكيل TLS أمام الكومة. الملفات نفسها **مُسلَّمة**: `docker-compose.yml`، `infrastructure/docker/backend.Dockerfile`، `infrastructure/docker/frontend.Dockerfile`، `infrastructure/docker/backend-entrypoint.sh`، `.dockerignore`، `.env.example`، مع فحوص `tests/acceptance/test_container_config.py` ومهمة `containers` في CI.
4. اختبار `downgrade -1` على PostgreSQL واختبار الاستعادة/التراجع في بيئة مطابقة: دورة `upgrade head → downgrade base → upgrade head` نُفِّذت على PostgreSQL في مهمة `check` من CI عبر `tests/test_postgres_parity.py` (عند ضبط `NEXUS_TEST_POSTGRES_URL`)، وعلى SQLite في `bash scripts/check.sh` عبر `tests/test_deployment_upgrade_rollback.py`؛ وعملية النسخ/الاستعادة الفعلية وترقية قاعدة تحتوي بيانات فعلية نُفِّذتا على PostgreSQL 16.2 عبر `tests/test_postgres_deployment.py` (§5.4 و§5.5)؛ أما الإرجاع عبر وسم الصورة فما زال غير مُنفَّذ.
5. تشغيل رحلة E2E كاملة على نفس artifact/الإعداد مع متصفحات Playwright، وإثبات نجاحها من check run للرأس المراد نشره.
6. توثيق نطاق الوصول الخارجي، المالك المسؤول، النسخ الاحتياطي، تحديثات الاعتماديات والاستجابة للحوادث.

لا توجد حاليًا خطوات blue/green أو canary، ولا rollback تلقائي، ولا uptime/SLO معلن. لا تستخدم خطة تصميمية مستقبلية كإجراء قابل للتنفيذ.

## 7. قائمة بوابة الإصدار

| البوابة | الدليل المقبول | الحالة في الشجرة الحالية |
|---|---|---|
| CI الأخضر للرأس المراد نشره | check runs من GitHub: `validate`, `typecheck`, `check`, `e2e`, `containers` | يجب فحصه للـ PR الحالي؛ ليس نتيجة مضمونة من وجود YAML. |
| فحوص Python والواجهة | `bash scripts/check.sh`, `npx tsc --noEmit`, `npm test`, `npm run build` | أوامر موجودة؛ سجل البيئة/النتائج الحالية في `docs/DEVELOPMENT_LOG.md`. |
| إعداد أسرار production | secret manager موثق | ⚠️ Partial — الإجراء موثَّق في §5.3 وحماية `${VAR:?…}` مُسلَّمة؛ مدير الأسرار الخارجي نفسه غير مُهيَّأ/Not started. |
| نشر/حاويات قابلة للتكرار | ملفات نشر + smoke test | Partial — ملفات الحاويات (§2.5) وإقلاع مُتحقَّق منه في مهمة `containers`؛ تبقى registry/توقيع ووكيل TLS والنسخ الاحتياطي الآلي غير مُسلَّمة. |
| PostgreSQL parity/rollback | run حديث على PostgreSQL واختبار downgrade | `upgrade head` على PostgreSQL الفارغ مُتحقَّق في مهمة `containers`؛ دورة `downgrade base`/`upgrade head` نُفِّذت في مهمة `check` عبر `tests/test_postgres_parity.py`؛ نسخ/استعادة `pg_dump`/`pg_restore` وترقية قاعدة تحتوي بيانات فعلية نُفِّذتا على PostgreSQL 16.2 عبر `tests/test_postgres_deployment.py`؛ الإرجاع بالوسوم غير مُنفَّذ. |
| جسر browser محمي | خدمة فعلية وفحوص بروتوكول/Origin/credential | Partial؛ خدمة Python داخل العملية، ولا يوجد مشغل مستقل كامل. |

## 8. التوافق مع المواصفة

`docs/SPEC.md §3.2` يجعل loopback-only bridge، Origin validation، pairing credential، وعدم تسجيل محتوى prompt/response ضوابط إلزامية. تشرح `docs/security/SECURITY.md` الضوابط المنفذة والحدود. لا يغيّر هذا الدليل تلك المتطلبات، ولا يعتبر المواصفات المستقبلية دليلًا على أن التطبيق نشرها بالفعل. سجل الأعمال غير المنجزة في `docs/IMPLEMENTATION_STATUS.md`.

**توافق تكوين الحاويات مع `docs/SPEC.md §10`:** التخطيط المستهدف يذكر `docker-compose.yml` في الجذر و`infrastructure/docker/` — مُسلَّمان بهذه الأسماء والمواقع. **ومع `docs/SPEC.md §6` الطور 5:** ما سُلِّم هو عناصر تشغيل الحاويات للكومة (صور، compose، فحوص صحة، دليل تشغيل) وهو ما كان يعطّل إيقاع هذا الطور؛ أما بيئة العزل Docker-based للوكلاء بحدود CPU/ذاكرة/شبكة فما زالت غير مُنفَّذة، وتُبلَّغ كـ**blocked** حيث لا Docker على المُضيف ولا تُزيَّف (`docs/SPEC.md §6 Phase 5 DoD`). لا تدّعي أن الطور 5 مكتمل.