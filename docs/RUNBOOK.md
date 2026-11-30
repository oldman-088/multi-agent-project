# كتاب التشغيل — NEXUS AGENT OS / Operations Runbook

> **تحديث الحالة (2026-11-30 مع `AATM-12b3782b`):** تم مراجعة هذا الكتاب كاملًا في هذه المهمة ضد إعدادات الحاويات الحالية (`docker-compose.yml`، `infrastructure/docker/*.Dockerfile`، `.env.example`)، وحُلِّلت التناقضات القديمة — منها الادعاء بأن الخلفية `[pending]` رغم وجودها في الشجرة، وأن الكومة «غير مكتملة»، وأن الحاويات لا تُعيد التشغيل رغم `restart: unless-stopped`. إجراء **النشر الموثوق للإنتاج** (TLS، إدارة الأسرار، استمرارية البيانات، ترقية/إرجاع الهجرات، فحوص الصحة) مُوثَّق في §7، وهو مطابق لما توفره الشجرة حاليًا. وفي مهمة `AATM-12b3782b` نُفِّذت على PostgreSQL 16.2 حقيقي دورة نسخ احتياطي/استعادة فعلية بأدوات `pg_dump`/`pg_restore` (§7.4)، وترقية قاعدة تحتوي بيانات فعلية (§7.5)، وتجربة TLS أمام الخلفية (§7.2)، وكلها مُغطاة آليًا في `tests/test_postgres_deployment.py` ضمن `bash scripts/check.sh` (عند ضبط `NEXUS_TEST_POSTGRES_URL`). استخدم `docs/INSTALL.md` للتثبيت، و`docs/DEVELOPMENT.md` للتطوير، و`docs/DEPLOYMENT.md` للنشر، و`docs/IMPLEMENTATION_STATUS.md` للحالة الحالية. لا تنقل أرقام الاختبارات/CI القديمة هنا إلى تقرير جديد.

| | |
|---|---|
| **المسار (Path)** | `docs/RUNBOOK.md` |
| **الإصدار (Version)** | 1.1 — راجع ومصحَّح ضد رأس `main` (`7e7d13a`) مع `AATM-890f4833` |
| **النطاق (Scope)** | النظام المتكامل كما هو موجود فعليًا في هذا المستودع: شريحة الواجهة الأمامية + محرّك سجل المهام + بوابة الجودة + خط CI |
| **مرجعية عليا (Upstream spec)** | `docs/SPEC.md` (§9 بوابة الجودة، §10 تخطيط المستودع، §11 الوثائق المطلوبة) |
| **العقود (Contracts)** | `docs/API.md` (عقد REST للواجهة) · `docs/ORCHESTRATION.md` (عقد سجل المهام) |
| **وثيقة التسليم الشقيقة** | `docs/DELIVERY.md` |

> **دليل العلامات (legend).**
> `[pending]` = المسار أو القدرة مذكوران للمرجعية المعمارية، **ولم يُسلَّما بعد** في هذا المستودع. لا يُعدّ أي أمر تشغيل جاهزًا ما لم يَرِد بدونه.
> كل أمر في هذا الكتاب نُفِّذ فعلًا أثناء إعداد التسليم، ونتيجته مسجّلة في §11.

> **قاعدة الأمانة (docs/SPEC.md §3.3).** لا يصف هذا الكتاب ميزة وهمية. ما لم يُبنَ مذكور صراحةً على أنه غير مسلَّم، مع الأمر الذي سيكون متاحًا عند بنائه.

---

## 1. ما هو النظام المتكامل اليوم (What is actually deployable)

النظام المُسلَّم هو **نواة تشغيلية بوجهَين**، يعمل كل وجه منها مستقلًا وتُغطّيه بوابة جودة خاصة:

| المكوّن | المسارات الموجودة | حالته | كيف يُشغَّل |
|---|---|---|---|
| واجهة الويب (React + Vite + TS) | `frontend/` · `vite.config.ts` · `tsconfig.json` | ✅ مسلَّم | `npm run dev` |
| عميل API المُوثَّق (طبقة الشبكة الوحيدة) | `frontend/src/api/client.ts` | ✅ مسلَّم | يُستهلك من الصفحات |
| محرّك سجل المهام (قارئ + مدقّق) | `orchestrator/manifest.py` | ✅ مسلَّم | يُستدعى من الاختبارات أو من سطر Python (انظر §3.4) |
| بوابة الجودة | `scripts/check.sh` | ✅ مسلَّم | `bash scripts/check.sh` |
| خط CI | `.github/workflows/ci.yml` | ✅ مسلَّم (4 مهام) | يعمل تلقائيًا على `main` وPRs |
| حزمة اختبارات E2E للرحلات | `tests/e2e/spec_journeys.spec.ts` | ✅ مسلَّمة وتُشغَّل في مهمة `e2e` من CI (تتطلب خلفية + واجهة، وكلاهما مسلَّم) | `npx playwright test` بعد تشغيل الكومة |
| الخلفية (FastAPI) و`backend/app/main.py` | ✅ مسلَّمة | `uvicorn backend.app.main:app` على `:8000` | انظر §5 (المسار المباشر) و§6 (الحاويات) |
| الجسر المحلي للمتصفح `integrations/browser-bridge/` | — | `[pending]` غير مسلَّم كخدمة مستقلة | انظر §5 و§6 |
| تكوين الحاويات (compose + Dockerfiles) | `docker-compose.yml` · `infrastructure/docker/` · `.dockerignore` · `.env.example` | ✅ مسلَّم (تحقّق في مهمة `containers` من CI) | `docker compose up -d` — انظر §6 |

**خلاصة التشغيل:** التكامل الموجود هو: **واجهة + خلفية FastAPI + عقد REST وسجل المهام + بوابة جودة + CI**، وقد أضاف `AATM-cd55e4a7` كومة حاويات محلية (واجهة + خلفية + PostgreSQL 16 + فحوص صحة) تُشغَّل من §6. التشغيل المحلي بدون Docker يبقى المسار المرجعي للتطوير (§3 و§5). الجسر المحلي للمتصفح ما زال `[pending]` كخدمة مستقلة، لذلك لا تُشغَّل رحلة المتصفح الكاملة داخل كومة الحاويات بعد — أما رحلات E2E فتعمل في مهمة `e2e` من CI ضد الكومة المباشرة.

---

## 2. الاشتراطات (Prerequisites)

### 2.1 اشتراطات إلزامية

| الأداة | الحد الأدنى | مصدر الاشتراط | ملاحظة |
|---|---|---|---|
| Python | `>=3.12` لـ CI؛ `>=3.11` للحزمة الجذرية | `requires-python` في `pyproject.toml`، و`python-version: "3.12"` في CI | التحقق المحلي جرى على 3.11.2 ونجح |
| Node.js | 20 (CI) | `actions/setup-node@v4` في `.github/workflows/ci.yml` | التحقق المحلي جرى على 22.22.3 ونجح |
| npm | أي إصدار حديث مع `npm ci` | يشترط وجود `package-lock.json` | — |
| git | أي إصدار حديث | عمل الفروع/الـ PRs وفق `AGENTS.md` | — |
| `curl` | أي إصدار | خطوة انتظار الصحة في مهمة `e2e` (`wait_http`) | محليًا يُغني عنه المتصفح |

### 2.2 اشتراطات غير مطلوبة حاليًا (قيد الانتظار)

- **Docker Engine + Docker Compose v2: مطلوبان فقط لوضع الحاويات (§6)**، وغير مطلوبَين للمسار المباشر (§3/§5). `docs/SPEC.md §1.1` يُلزم بتسجيل توفّر Docker في كل جلسة؛ سجّله: **غير متوفر في بيئة التسليم لهذه الجلسة**، لذلك نُفِّد إقلاع الكومة وفحوص صحتها في مهمة `containers` من `.github/workflows/ci.yml` (سجلّ الفحص في §11) لا على جهاز المطوّر. غياب Docker على المُضيف لا يُعطِّل بوابة الجودة.
- **PostgreSQL**: غير مطلوبة للمسار المباشر — الخطة المعيارية المحلية هي SQLite (WAL) وفق `docs/SPEC.md §4.2` — لكنها **خدمة مُسلَّمة داخل كومة الحاويات** (§6) لأن المواصفة تُلزم PostgreSQL للنشر متعدد المستخدمين؛ الترحيلات تُطبَّق آليًا في `entrypoint` الخلفية. **Redis / RabbitMQ**: غير مطلوبة ولا مُهيَّأة (الطابور والناقل داخل العملية).
- **متصفحات Playwright**: لازمة فقط لتشغيل رحلات E2E (§9) `npx playwright install --with-deps chromium`. الخلفية والواجهة كلاهما مسلَّم، لذلك تُشغَّل الرحلات فعليًا في مهمة `e2e` من CI (و محليًا عند تشغيل الكومة كما في §5).

### 2.3 متغيّرات البيئة

لا يقرأ أي كود مسلَّم متغيّرات بيئة إلزامية: التشغيل المحلي للواجهة يعمل بقيمه الافتراضية. المتغيّرات التالية يفرضها **خط CI** وستلزم الخلفية عند تسليمها `[pending]`؛ مذكورة هنا لأنها جزء من تعريف «جاهزية التشغيل»:

| المتغيّر | قيمته في CI | الاستخدام | إلزاميته الآن |
|---|---|---|---|
| `API_BASE_URL` | `http://127.0.0.1:8000` | أصل الخلفية: هدف وكيل Vite في `vite.config.ts` وأصل `request.fetch` في الاختبارات | اختيارية (لها قيمة افتراضية) |
| `PLAYWRIGHT_BASE_URL` | `http://127.0.0.1:3000` | أصل الواجهة الذي تقاد عليه الرحلات | اختيارية |
| `NEXUS_DATABASE_URL` | `sqlite+aiosqlite:////tmp/nexus_ci.db` | مسار SQLite **مُطلق** لتتطابق ترحيلات Alembic مع تشغيل uvicorn | مطلوبة (الخلفية مسلَّمة) |
| `NEXUS_JWT_SECRET` | قيمة مؤقَّتة صالحة للـ runner فقط | توقيع الجلسات | مطلوبة (الخلفية مسلَّمة) |
| `NEXUS_ENCRYPTION_KEY` | قيمة مؤقَّتة صالحة للـ runner فقط | تشفير الأسرار في الحالة الراكدة | مطلوبة (الخلفية مسلَّمة) |
| `NEXUS_ALLOWED_ORIGINS` | `http://127.0.0.1:3000,http://localhost:3000` (مهمة `containers`) | قائمة Origins المسموح بها في مصافحة WebSocket والجسر | مطلوبة في الحاويات: تُمرَّر من `.env`، وتُضاف إليها أصول الوصول الفعلية |
| `NEXUS_ENV` | `production` (مهمة `containers`) | وسم البيئة الذي يقرأه `get_settings()`؛ يُميِّز كومة النشر عن وضع التطوير | اختيارية (افتراضي `development`) |
| `NEXUS_TEST_POSTGRES_URL` | `postgresql://nexus:<قيمة runner مؤقَّتة>@127.0.0.1:5432/postgres` (خدمة `postgres:16` في مهمة `check`) | فحص تكافؤ PostgreSQL: `tests/test_postgres_parity.py` ينفّذ عليه دورة `upgrade head → downgrade base → upgrade head` ويقارن المخطط بـ SQLite وبِـ ORM، ولا يلمس قاعدة البيانات المُشار إليها (يُنشئ قاعدة عابرة ويسقطها) | اختيارية: عند غيابها يُتخطّى الفحص بسبب مُسجَّل، ولا يُعدّ نجاحًا |

> **قاعدة أسرار صارمة (`AGENTS.md` §4).** لا يُلتزم أي `.env` ولا أي مفتاح حقيقي. قيم CI مُخصَّصة للـ runner المؤقَّت ولا تصلح للإنتاج (المُصرَّح بذلك في تعليق الملف نفسه: «throwaway runner values, not real credentials»). ملف القالب `.env.example` **مُسلَّم** في جذر المستودع مع كومة الحاويات (§6): مفتاحان فارغان يُجبران `docker compose` على الرفض، و`.env` نفسه مُستثنى في `.gitignore` و`.dockerignore` معًا فلا يُلتزم ولا يدخل الصورة. لا تُضع فيه قيمة حقيقية ثم ترفعها: القالب وحده المتتبَّع.

---

## 3. خطوات التشغيل — المسار المُختبَر (الواجهة + بوابة الجودة)

هذا هو **المسار الوحيد القابل للتنفيذ بالكامل اليوم**. كل أمر نجح فعليًا (انظر §11).

```bash
# 0) من جذر المستودع
git status --porcelain            # يجب أن يكون نظيفًا قبل التشغيل

# 1) اعتماديات Node (تُثبَّت من package-lock.json فقط)
npm ci

# 2) بوابة الجودة Python (ruff + mypy + pytest) — انظر §3.1 عند وجود PEP 668
python3 -m venv .venv
# المجموعة الإضافية `postgres` تُثبّت asyncpg لفحص تكافؤ PostgreSQL (اختياري محليًا)
.venv/bin/python -m pip install -e ".[test]"
bash scripts/check.sh             # المطلوب: السطر الأخير "CHECK PASSED"

# 3) البوابتان الأخريان
npx tsc --noEmit                  # لا مخرجات = نجاح
npm test                          # vitest run

# 4) تشغيل الواجهة للتنمية
npm run dev                       # يستمع على 0.0.0.0:3000  (root = frontend/)
```

**التحقّق البصري بعد الخطوة 4:** افتح `/` → تظهر «Command Center» مع رابطَين (Chat / Agents)؛ و`/chat` و`/agents` تعرضان حالة تحميل ثم حالة خطأ نظيفة إن لم تكن الخلفية تعمل (الطلب يرجع `500` من وكيل Vite مع `ECONNREFUSED 127.0.0.1:8000` في سجل المطوّر). هذا **سلوك مُتوقَّع ومُختبَر** — لا عطل؛ انظر §10 و§11.

### 3.1 بيئة Python مُدارة خارجيًا (PEP 668)

على أوبونتو/ديبيان الحديث يفشل `pip install` مباشرةً بـ `error: externally-managed-environment`. الحل المعتمد (وهو ما يفعله CI ببيئة نظيفة):

```bash
python3 -m venv .venv && .venv/bin/python -m pip install -e ".[test]"
bash scripts/check.sh          # يكتشف .venv/bin/python تلقائيًا ويستخدمه

# فحص تكافؤ PostgreSQL (اختياري): يتطلب خادمًا + حزمة asyncpg `.[postgres]`.
# بدون NEXUS_TEST_POSTGRES_URL تُتخطّى فحوص PostgreSQL بسبب مُسجَّل، لا بنجاح مزيّف.
.venv/bin/python -m pip install -e ".[postgres]"
NEXUS_TEST_POSTGRES_URL="postgresql://user:password@127.0.0.1:5432/postgres" \
  .venv/bin/python -m pytest tests/test_postgres_parity.py -q
```

`scripts/check.sh` يلتقط `.venv/bin/python` تلقائيًا إن وُجد؛ ويمكن تجاوز المفسّر صراحةً بـ `PYTHON=<path> bash scripts/check.sh`.

### 3.2 أوضاع بوابة الجودة (تشخيص أسرع)

```bash
bash scripts/check.sh style    # ruff check + ruff format --check فقط
bash scripts/check.sh types    # mypy (strict) على orchestrator فقط
bash scripts/check.sh tests    # pytest tests/orchestrator -q فقط
bash scripts/check.sh bogus    # usage + exit 2  (سلوك مقصود)
```

### 3.3 بناء نسخة الإنتاج للواجهة

```bash
npm run build      # vite build  ←  المخرجات في frontend/dist (مستثنى من git)
npx vite preview   # اختياري: خادم تقديم لمجلد المخرجات نفسه (لا سكربت preview في package.json)
```

> **ملاحظة تشغيلية:** `package.json` يعرّف سكربتات `dev`, `start:frontend`, `build`, `typecheck`, `test`, `test:watch` فقط — لا `preview` ولا سكربت موحَّد لرفع الواجهة والخلفية معًا؛ لذلك يُستدعى `npx vite preview` مباشرة (يقرأ `vite.config.ts` نفسها: نفس `root` ونفس `build.outDir`).

ملاحظة على مسار المخرجات: `vite.config.ts` يعرّف `build.outDir = 'dist'` مع `root = 'frontend'`، فمجلد المخرجات هو `frontend/dist` وليس `dist/` في الجذر. لا يوجد خادم تقديم للملفات الثابتة مسلَّم — النشر عبر حاويات (§6) هو ما سيقدمه.

### 3.4 تشغيل سجل المهام (محرّك التنسيق)

المحرّك مسلَّم كقارئ/مدقّق تعاقدي، ويُشغَّل على مستند JSON (مثال مُجرَّب فعليًا على أحد مثالي العقد):

```bash
.venv/bin/python - <<'PY'
from orchestrator.manifest import load_manifest, ready_tasks
tasks = load_manifest("tasks.json")            # أي سجل بصيغة docs/ORCHESTRATION.md
print(len(tasks), "task(s);", len(ready_tasks(tasks)), "ready")
PY
```

`tasks.json` **ملف تشغيلي لمُدخِل النظام**، ليس مُستودَعًا في git؛ النموذج الكامل في `docs/ORCHESTRATION.md` §5. أي انحراف عن العقد يرفع `ManifestError` باسم المهمة/الحقل المعطوب — رسائله مفصَّلة في §10 (أسطر `ManifestError`).

---

## 4. نموذج المنفذات والاصطلاحات

| الدور | المنفذ | مصدر التعريف | ملاحظات |
|---|---|---|---|
| خادم Vite للواجهة | `3000` على `0.0.0.0` | `vite.config.ts` (`server.host/port`) | `allowedHosts: true` كي يعمل عبر وكلاء المعاينة |
| وكيل `/api` → الخلفية | هدف `API_BASE_URL`، افتراضيًا `127.0.0.1:8000` | `vite.config.ts` | `changeOrigin: true` |
| خلفية FastAPI (uvicorn) | `8000` | أمر CI في `e2e` | `uvicorn backend.app.main:app` — الشريحة `[pending]` |
| الجسر المحلي للمتصفح | `127.0.0.1` فقط، منفذ قابل للضبط | `docs/SPEC.md §3.2 / §6 Phase 1` | **لا يربط على واجهة شبكية أبدًا**؛ الشريحة `[pending]` |

قاعدة معمارية لا تُنقض (`AGENTS.md` §6): مصدر الواجهة يستخدم مسارات نسبية `/api/...` و`/ws/...` دائمًا، ولا يكتب `localhost`/`127.0.0.1`. الاختبار `frontend/src/__tests__/no-direct-api-calls.test.ts` يفرض أن `frontend/src/api/client.ts` وحده يلمس الشبكة، و`frontend/src/api/client-contract.test.ts` يفرض تطابق `docs/API.md` مع `API_ENDPOINTS` في الاتجاهين.

---

## 5. تشغيل الكومة الكاملة (واجهة + خلفية + قاعدة بيانات)

> **الحالة:** مسلَّم. الأوامر أدناه هي **نفسها** التي ينفذها CI حرفيًا في مهمة `e2e`، وتُشغَّل كومة مباشرة بلا Docker (واجهة + خلفية + SQLite). للمسار بأمر واحد مع PostgreSQL 16 انظر §6.

```bash
# 1) ترحيل قاعدة البيانات (من مجلد backend/)
export NEXUS_DATABASE_URL="sqlite+aiosqlite:////tmp/nexus_local.db"
export NEXUS_JWT_SECRET="<قيمة عشوائية طويلة، لا تُلتزم>"
export NEXUS_ENCRYPTION_KEY="<مفتاح 32-byte عشوائي، لا يُلتزم>"
# backend/alembic.ini و backend/app/main.py: [pending] — غير مسلَّمتَين
(cd backend && alembic upgrade head)

# 2) الخلفية (نافذة طرفية)
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# 3) الواجهة (نافذة طرفية، من جذر المستودع) مع توجيه الوكيل للخلفية
API_BASE_URL=http://127.0.0.1:8000 npm run dev
```

**تحقّق التشغيل (Health checks):**

```bash
curl -fsS http://127.0.0.1:8000/api/health    # الخلفية جاهزة (المسار المعتمد في CI)
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/    # 200
curl -fsS http://127.0.0.1:3000/api/agents    # الوكيل يمرّر /api إلى الخلفية
```

الفحص الثالث هو الأهم: يثبت أن **الواجهة + الوكيل + الخلفية** تعمل سويًا عبر مسار نسبي — وهو بالضبط ما تنتظره خطوة `wait_http` في CI (60 محاولة بفاصل ثانية ثم فشل).

---

## 6. الحاويات: التكوين المُسلَّم وكيفية تشغيله

**تسلَّم `AATM-cd55e4a7-3b58-46b4-924c-47f5289481ca` تكوين الحاويات المحلي** وفق هذا الكتاب حرفيًا (بنود «مسار التصعيد» القديمة): `docker-compose.yml` في الجذر، و`Dockerfile` لكل خدمة تحت `infrastructure/docker/`، وأمر تحقّق في CI يشغّل `docker compose config` ثم الإقلاع وفحص الصحة.

| العنصر | الملف | ما يفعله |
|---|---|---|
| صورة الخلفية | `infrastructure/docker/backend.Dockerfile` | `python:3.12-slim`، سياق البناء = جذر المستودع، `pip install ".[postgres]"` (تضيف `asyncpg`)، مستخدم غير امتيازي `nexus`، `ENTRYPOINT` يشغّل `alembic -c backend/alembic.ini upgrade head` ثم `uvicorn backend.app.main:app` على `:8000`، و`HEALTHCHECK` يستعلم `/api/health` بـ Python stdlib |
| صورة الواجهة | `infrastructure/docker/frontend.Dockerfile` | مراحل: `npm ci` ثم `npm run build` ثم صورة `node:20-alpine` تخدم `frontend/dist` بـ `vite preview` على `:3000`، و`HEALTHCHECK` يستعلم `GET /` |
| التهيئة | `docker-compose.yml` | خدمات `db` (PostgreSQL 16-alpine بحجم مُسمًّى) و`backend` و`frontend`، مع `depends_on: condition: service_healthy` وشبكة جسر معزولة |
| استثناء البناء | `.dockerignore` | يُبقي `.git` و`.env*` و`node_modules` و`.venv` وقواعد `*.db` والمخرجات خارج الصورة |
| قالب البيئة | `.env.example` | مفاتيح كومة الحاويات بلا أي قيمة سرّية |

**طريقة التشغيل (نفسها في §2.5 من `docs/DEPLOYMENT.md`):**

بلا إعداد يدوي، أمر واحد يولّد `.env` بقيم عشوائية قوية ثم يبني ويشغّل الكومة كاملة (خدمات `db` ثم `backend` ثم `frontend` بترتيب الصحة): `./scripts/docker-up.sh -d` (وله `--init-only` لتجهيز الملف فقط). البديل اليدوي:

```bash
cp .env.example .env                                  # ثم املأ القيم الفارغة الثلاثة
docker compose config --quiet                          # تحليل ثابت قبل أي إقلاع
docker compose up -d --build
curl -fsS http://127.0.0.1:8000/api/health                      # الخلفية + قاعدة البيانات
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/   # الواجهة
curl -fsS http://127.0.0.1:3000/api/health                       # الواجهة + الوكيل + الخلفية
docker compose ps                                               # healthy/healthy/healthy
docker compose down                                             # بلا حذف الحجم
docker compose down -v                                          # حذف حجم PostgreSQL
```

**ثلاث قواعد لا تُنقض في هذا التكوين:**

1. **لا أسرار في ملفات الحاويات.** `POSTGRES_PASSWORD` و`NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` تُقرأ حصريًا بصيغة `${VAR:?…}` من بيئة المشغّل/`.env`؛ لا قيمة مكتوبة في `docker-compose.yml` ولا في أي `Dockerfile`، ولا قيمة افتراضية لثلاثة منها.
2. **Origin مُصرَّح به.** `NEXUS_ALLOWED_ORIGINS` هو قائمة Origins المسموح بها في مصافحة WebSocket والجسر (`backend/app/main.py`)؛ في الحاويات يجب أن يضم الأصل الذي يفتحه المتصفح فعليًا (`http://127.0.0.1:3000` افتراضيًا)، وعند وضع الكومة خلف proxy عام أضِف الأصل العام هناك — القائمة لا تُشتق تلقائيًا من `Host`.
3. **البيئة مُعلَنة صراحة.** `NEXUS_ENV` يُضبط على `production` في الكومة (القيمة الافتراضية في `backend/app/core/config.py` هي `development`)، وهو ما يمنع الاعتماد على وضع التطوير عند تغيير السلوك المستقبلي المرتبط به.
4. **لا تعريض على الشبكة.** المنافذ منشورة على `127.0.0.1` حصرًا (`127.0.0.1:8000:8000` و`127.0.0.1:3000:3000`)، و`5432` غير منشور أصلًا. الربط داخل الحاوية على `0.0.0.0` ضروري ليعمل تمرير الشبكة، والمنشور يبقى loopback.
5. **لا حاوية للجسر المحلي.** `integrations/browser_bridge/` يرفض أي رابط غير loopback في `integrations/browser_bridge/protocol.py`، ولا نقطة بدء مستقلة له؛ تشغيله في حاوية يعرض المتصفح الحقيقي للشبكة ويخالف `docs/SPEC.md §3.2`. لذلك يبقى الجسر على المضيف، وتبقى شريحة تشغيله كخدمة `[pending]`.

**الحالات المُتحقَّق منها ومواطن النقص (بدون تجميل):**

- ✅ إقلاع الكومة وفحوص صحتها مُتحقَّق منها في CI: مهمة `containers` في `.github/workflows/ci.yml` تبني الصورتين، وتشغّل `docker compose config` قبل `up`، وتنتظر `healthy` لكل خدمة، ثم تثبت `GET /api/health` من الخلفية ومن خلال وكيل الواجهة، و`status: ok` و`database: ok` من `SELECT 1` الحقيقي على PostgreSQL.
- ✅ ترحيل Alembic على PostgreSQL فارغ مُتحقَّق منه في نفس المهمة (سجل `Running upgrade → 0001_initial_schema`).
- ✅ دورة الترقية/الإرجاع: على PostgreSQL نُفِّذت `upgrade head → downgrade base → upgrade head` في مهمة `check` من CI عبر `tests/test_postgres_parity.py` (عند ضبط `NEXUS_TEST_POSTGRES_URL`)؛ وعلى SQLite نُفِّذت الدورة (بما فيها الصيغة `downgrade -1`) محليًا في `bash scripts/check.sh` عبر `tests/test_deployment_upgrade_rollback.py` — التفاصيل والحدود في §7.5.
- ✅ نسخ/استعادة فعلي على PostgreSQL 16.2 (2026-11-30): `pg_dump -Fc` أنتج أرشيفًا غير فارغ (52,027 بايت في التشغيل المرجعي) و`pg_restore` إلى قاعدة فارغة أعاد كل الصفوف والمراجعة `0001_initial_schema` — مُغطى آليًا في `tests/test_postgres_deployment.py` (عند ضبط `NEXUS_TEST_POSTGRES_URL` مع أدوات `pg_dump`/`pg_restore`)، والتفاصيل في §7.4.
- ✅ ترقية قاعدة تحتوي بيانات فعلية (2026-11-30): `alembic upgrade head` على القاعدة المستعادة المُملوءة نجح وبقي عند الرأس مع بقاء الصفوف، وإعادة تشغيله على قاعدة مُهاجَرة مُملوءة كانت no-op حافظت على البيانات — التفاصيل في §7.5.
- ✅ مسار TLS مُختبَر (2026-11-30): الخلفية ردّت `GET /api/health` عبر HTTPS بمصافحة TLSv1.3 و`status: ok`/`database: ok`، والمنفذ رفض HTTP العادي — التفاصيل في §7.2. إنهاء TLS في وكيل خارجي أمام الكومة ما زال مسؤولية المشغّل.
- ⛔ **غير مُتحقَّق منه:** الإرجاع عبر وسم الصورة (إعادة الإقلاع بالوسم السابق)، وسجل صور (registry) وتوقيع. كل ادّعاء بإحداها كذب.
- ⛔ **الطور 5 من `docs/SPEC.md` (sandbox العزل) ما زال غير مُسلَّم**: الحاويات هنا تُشغّل الكومة، لا تُعزل تنفيذ وكلاء. إن لم يكن Docker متوفرًا على المُضيف تُبلَّغ تلك المرحلة كـ **blocked** ولا تُزيَّف (`docs/SPEC.md §6 Phase 5 DoD`).

**النشر الموثوق للإنتاج:** إجراء TLS، إدارة الأسرار، استمرارية البيانات، ترقية/إرجاع الهجرات وفحوص الصحة مُوثَّق كخطوات فعلية في §7 من هذا الكتاب (و§5 من `docs/DEPLOYMENT.md`).

**متى تُستعمل الحاويات ومتى لا:** وضع `vite preview` يخدم أثرًا ثابتًا عبر خادم معاينة Vite — صالح للمحاكاة المحلية والاستعراض، وليس خادم إنتاج مُقوَّى (لا TLS، لا ضغط، لا تحديد معدّل). النشر الحقيقي يتطلب خادمًا ثابتًا مُدَارًا أو CDN أمام TLS، وهو ما زال `[pending]`.

## 7. النشر الموثوق للإنتاج (خطوات فعلية)

هذا القسم هو **خطوات النشر الفعلية للإنتاج الموثوق**، مطابقة لإعدادات الحاويات الحالية (`docker-compose.yml`، `infrastructure/docker/backend.Dockerfile`، `infrastructure/docker/frontend.Dockerfile`، `.env.example`). لا يغيّر أي واجهات API. التوسع المفصَّل موجود في §5 من `docs/DEPLOYMENT.md`؛ هنا الإجراء المُختبَر للمشغّل.

### 7.1 الحدود أولًا

الشجرة توفّر كومة حاويات قابلة للتكرار (خدمات `db`/`backend`/`frontend`، فحوص صحة، هجرات في المدخل، حجم بيانات مُسمًّى، حماية أسرار `${VAR:?…}`). لا توفّر TLS termination، ولا سجل صور (registry) وتوقيع، ولا نسخ احتياطي آلي، ولا مراقبة مجمَّعة، ولا blue/green — هذه مسؤوليات المشغّل أو تُسلَّم لاحقًا، ويجب تسجيلها كـ **Blocked** حتى تُبنى، لا تُزيَّف.

### 7.2 TLS وحدود الشبكة

لا يوجد TLS داخل الشجرة: ضع الكومة خلف proxy/CDN مُدار **يُنهي TLS** بشهادة صالحة وتجديد آلي، واجعل HTTPS إلزاميًا. المنافذ تبقى منشورة على `127.0.0.1` في `docker-compose.yml` — لا تفتحها للعامة؛ الوكيل هو الوجه العام الوحيد. بعد إنهاء TLS، **حدّث `NEXUS_ALLOWED_ORIGINS` لتضم الأصل العام الجديد** (القائمة لا تُشتق من `Host`)، وإلا يُرفَض Upgrade WebSocket `/ws/runs/{id}` من المتصفح. cookie الجلسة يضبط `HttpOnly` و`SameSite=Lax` لكنه **لا يضبط `Secure`**: عدّل التطبيق واختبر على HTTPS حقيقي قبل اعتماد جلسات إنتاج (قيد تطبيقي موثَّق، انظر §7.6). الجسر المحلي للمتصفح يبقى على `127.0.0.1`/`::1` حصرًا ولا يُنشر كحاوية.

**ما تم اختباره فعليًا (2026-11-30، `tests/test_postgres_deployment.py`):** شُغِّلت الخلفية خلف TLS حقيقي (شهادة ذاتية التوقيع مولَّدة في الاختبار، وuvicorn بـ`--ssl-certfile`/`--ssl-keyfile` على منفذ loopback عابر) ثم جُلب `GET /api/health` عبر HTTPS: ردّ `200` مع `status: ok` و`database: ok`، وتفاوضت المصافحة على TLSv1.3، وقُدِّمت شهادة نظير، بينما رفض المنفذ نفسه HTTP العادي — أي أن المنفذ TLS-only كما يتطلب النشر خلف وكيل. الشكل الثابت المُثبَّت في الاختبار نفسه: `docker-compose.yml` ينشر `127.0.0.1:8000:8000` و`127.0.0.1:3000:3000` فقط ولا ينشر `db`، و`infrastructure/docker/backend.Dockerfile` يربط uvicorn على `0.0.0.0:8000` داخل الحاوية، و`.env.example` يوثّق `NEXUS_ALLOWED_ORIGINS` (ويقبل أصل HTTPS عند ضبطه)، وفجوة `Secure` في cookie ما زالت مثبتة كما هي. **ما لم يُختبر:** إنهاء TLS في وكيل nginx/CDN أمام الكومة الكاملة — لا Docker في بيئة التحقق؛ الوكيل الخارجي ما زال مسؤولية المشغّل.

### 7.3 الأسرار

وفّر `POSTGRES_PASSWORD` و`NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` (و`NEXUS_DATABASE_URL` عند الاقتضاء) من **مدير أسرار/بيئة خارج Git**. الحماية المُسلَّمة: `docker-compose.yml` يقرأها بصيغة `${VAR:?…}`، فغيابها يُفشل `docker compose config` بدل تشغيل الكومة بمفاتيح تطوير. لا تُلتزم `.env` أبدًا (`.gitignore` و`.dockerignore` مستثنِيَان معًا)؛ القالب `.env.example` هو المتتبع الوحيد وقيم السرية فيه فارغة بعزم. للمزودين، استعمل مراجع `env:VAR_NAME` (فرض `validate_credential_ref`). احتفظ بمفتاح التشفير ثابتًا ما دامت الأسرار المشفرة تُقرأ، وسجّل تدوير الأسرار. وسم كل نشر بالوسم السابق للصورة (القيمة المسجَّلة في `.env.example`) — الإرجاع يعيد الإقلاع به (§7.5).

### 7.4 استمرارية البيانات

البيانات على حجم مُسمًّى `postgres-data`: `docker compose down` يُبقيها، و`docker compose down -v` يمحوها — لا تُنفَّذ دون موافقة المشغّل. النسخ والاستعادة إجراءان موثَّقان (غير آليين):

```bash
# النسخ: نسخة متسقة بتنسيق pg_custom، تُحفظ مشفرة خارج المضيف
docker compose exec -T db pg_dump -U nexus -Fc nexus > "nexus-$(date +%F).dump"
# الاستعادة: إلى قاعدة فارغة على حجم جديد، ثم اختبرها في بيئة معزولة
pg_restore -U nexus -d nexus_restored "nexus-$(date +%F).dump"
```

سجّل RPO/RTO واحتفاظ النسخ، و**اختبر الاستعادة فعليًا قبل الاعتماد**: وجود نسخة احتياطية دون اختبار استعادة لا يثبت الاستمرارية.

**ما تم اختباره فعليًا (2026-11-30، `tests/test_postgres_deployment.py` عند ضبط `NEXUS_TEST_POSTGRES_URL`):** نُفِّذت الدورة نفسها على PostgreSQL 16.2 حقيقي (يثبّته `SHOW server_version`، وهو عائلة 16 التي يثبّتها `docker-compose.yml` كـ`postgres:16-alpine`): هُوجِرَت قاعدة فارغة إلى الرأس، وأُدخلت بيانات فعلية (منظمة ومستخدم وعضوية وأداة)، ثم `pg_dump -Fc` أنتج أرشيفًا غير فارغ (52,027 بايت في التشغيل المرجعي)، و`pg_restore` إلى قاعدة فارغة جديدة نجح (رمز خروج 0) وأعاد كل الصفوف (منظمة 1، مستخدم 1، عضوية 1، أداة 1) مع المراجعة `0001_initial_schema` كما هي، وتطابقت الصفوف المحددة (slug المنظمة وبريد المستخدم) بعد الاستعادة. الاختبار يُنشئ قاعدتي `nexus_deploy_*` عابرتين ويسقطهما، ولا يلمس قاعدة `NEXUS_TEST_POSTGRES_URL` نفسها، ويتخطّى بسبب مُسجَّل عند غياب المتغير أو أدوات `pg_dump`/`pg_restore` — لا بنجاح مزيّف. وحُقِّق فعليًا (CI، 2026-11-30) أن الأدوات يجب أن تطابق إصدار الخادم: `pg_dump` 17+ أمام PostgreSQL 16 يفشل الاستعادة بـ`ERROR: unrecognized configuration parameter "transaction_timeout"` (إعداد في مقدمة الأرشيف لا تعرفه PostgreSQL 16) قبل لمس أي صف — فشل إصدار أداة لا فقدان بيانات؛ لذا تُنفَّذ الأدوات داخل حاوية `db` حيث يُصدر الاثنان معًا، و`tests/test_postgres_deployment.py` يفرض تطابق الإصدار الرئيسي (major) ويفشل برسالة إرشادية عند عدم التطابق. **ما لم يُختبر:** تنفيذ `docker compose exec ... pg_dump` داخل حاوية `db` نفسها — لا Docker في بيئة التحقق؛ الأوامر أعلاه هي نفسها التي يقرأها الاختبار مباشرة على الخادم.

### 7.5 ترقية الهجرات والإرجاع

الترقية: تُطبَّق الهجرة تلقائيًا في مدخل الخلفية (`alembic -c backend/alembic.ini upgrade head` قبل `exec` uvicorn، مع `set -eu` — فشل الترحيل يُوقف الإقلاع). ارفع صورة موسومة، ثم ارفع الكومة، ثم التحقّق:

```bash
docker compose up -d --build          # الترقية: الصورة الجديدة، والهجرة تُطبَّق في المدخل
curl --fail http://127.0.0.1:8000/api/health   # عبر الوكيل في النشر: https://<المضيف>/api/health
docker compose ps                     # db + backend + frontend: healthy
```

للنسخ القراءة: `NEXUS_RUN_MIGRATIONS=0` يتخطى الترحيل (مُتحقق منه في مهمة `containers` من CI).

الإرجاع — مستويان: (1) **وسم الصورة**: أعِد الإقلاع بالصورة السابقة (الوسم السابق المسجَّل في `.env.example`) — لا يحتاج هجرة عكسية؛ (2) **إرجاع المخطط**: `alembic downgrade -1` (خطوة واحدة) أو `downgrade base`، بعد التحقق من النسخة الاحتياطية وقابليتها للاستعادة. التراجع ليس بديلًا عن استعادة البيانات، وقد لا يعكس فقد البيانات.

**ما تم اختباره فعليًا:** دورة `upgrade head → downgrade base → upgrade head` و`downgrade -1` نُفِّذت على SQLite محليًا في هذا التسليم (وتتكرر آليًا في `bash scripts/check.sh` عبر `tests/test_deployment_upgrade_rollback.py`)؛ والدورة نفسها على PostgreSQL 16 تُنفَّذ في مهمة `check` من CI عبر `tests/test_postgres_parity.py` (عند ضبط `NEXUS_TEST_POSTGRES_URL`). وترقية قاعدة تحتوي بيانات فعلية نُفِّذت على PostgreSQL 16.2 عبر `tests/test_postgres_deployment.py` (2026-11-30): بعد الاستعادة من أرشيف `pg_dump` (§7.4) نُفِّذ `alembic upgrade head` على القاعدة المستعادة المُملوءة: نجح (رمز خروج 0)، وبقي `alembic current` عند الرأس `0001_initial_schema (head)`، وبقيت كل الصفوف كما هي؛ وإعادة تشغيله على قاعدة مُهاجَرة مُملوءة (كما يفعل المدخل عند كل إقلاع) كانت no-op حافظت على البيانات. الهجرة الوحيدة في الشجرة هي `0001_initial_schema`، فـ«الإصدار السابق» هنا هو القاعدة المستعادة/المُملوءة قبل الترقية. **ما لم يُختبر:** الإرجاع بالوسوم — لا Docker في بيئة هذا التسليم.

### 7.6 فحوص الصحة

- الخلفية: `GET /api/health` يُجري `SELECT 1` على قاعدة البيانات ويعيد `status`/`database`/`bridge`/`emergency_stop`. فحصه عبر الوكيل: `curl --fail https://<المضيف>/api/health`.
- الحاويات: `HEALTHCHECK` في الصورتين + فحوص `healthcheck:` في `docker-compose.yml` (`pg_isready` لـ`db`)، والترتيب مشروط بـ`service_healthy` لا بـ`sleep`؛ تظهر الحالة في `docker compose ps`.
- الفحص لا يثبت صحة كل worker أو الاتصالات الخارجية؛ راقب السجلات المنقحة والتنبيهات من خارج التطبيق. cookie الجلسة لا يضبط `Secure` — عدّل التطبيق واختبر على HTTPS قبل اعتماد الجلسات.

## 8. خط النشر: ما الذي يفحصه وما الذي يُتوقَّع منه

مهام `.github/workflows/ci.yml` الأربع، بشروطها الفعلية:

| المهمة | تعمل دائمًا؟ | البوابة | متى تُعطَّل (skip) |
|---|---|---|---|
| `validate` | ✅ دائمًا | `node tests/ci/check-ci-workflow.mjs` ثم `node tests/ci/check-delivery-docs.mjs` | لا تُعطَّل: بلا اعتماديات، Node built-ins فقط |
| `typecheck` | ✅ | `npm ci` + `npx tsc --noEmit` | الخطوات مُقيَّدة بـ `hashFiles('tsconfig.json')` |
| `check` | ✅ | `pip install -e ".[test]"` + `bash scripts/check.sh` | مُقيَّدة بـ `hashFiles('scripts/check.sh')` |
| `e2e` | ✅ (تنتظر `typecheck`) | detect → `npm ci` → تثبيت الخلفية → `playwright install` → `alembic upgrade head` → إقلاع الكومة + `npx playwright test` | **كل خطوة مُقيَّدة داخل الخطوة** بـ `steps.detect.outputs.*` |

**نقطتان تشخيصيتان حاسمتان:**

1. **الـ `detect` في مهمة `e2e` يجد الواجهة والخلفية معًا في الشجرة الحالية** (`frontend_present=true` و`backend_present=true`)، لذلك تشغّل المهمة الإقلاع المحلي وتشغل رحلات Playwright فعليًا. اقرأ نتيجة المهمة على رأس الـ PR المطلوب: لا يكفي وجود الخطوات في ملف workflow.
2. **شرط وجود `hashFiles` على الخطوة لا على المهمة.** وضع `hashFiles(...)` في `if:` على مستوى **المهمة** يجعل GitHub يرفض **الملف كله** (“workflow file issue”, صفر مهام). `tests/ci/check-ci-workflow.mjs` يمنع هذا آليًا.

دمج الـ PR: وفق `AGENTS.md` §3 — المدير (Project Director) يدمج عند اخضرار CI على commit الرأس بالضبط، ويتوقف لصاحب المشروع فقط عند CI أحمر/معلّق، أو تعارض دمج، أو سرّ مسرَّب/عمل تدميري. لا تُعطَّل حماية الفرع ولا يُدفَع قسرًا (force-push).

---

## 9. تشغيل رحلات E2E (عند توفّر الكومة كاملة)

```bash
# نافذة 1 و 2: شغّل الكومة كما في §5
export PLAYWRIGHT_BASE_URL="http://127.0.0.1:3000"
export API_BASE_URL="http://127.0.0.1:8000"
npx playwright install --with-deps chromium      # مرة واحدة لكل مشغّل
npx playwright test                              # كل المشاريع
npx playwright test --project=chromium           # سطح المكتب فقط
npx playwright test --headed --debug             # تشخيص تفاعلي
```

`playwright.config.ts` **لا** يعرّف `webServer` عمدًا — على المُشغِّل أن يبدأ الخدمة أولًا (إلا تداخلت مع بوابات الحزمة). المشاريع: `chromium` و`mobile-chrome` (Pixel 5). على CI فقط: `retries: 2`، `workers: 2`، `forbidOnly: true` (`test.only` متروك يُحمِّر البناء)، والمُبلِّغ `github`.

**قبل رفع أي عطل على E2E:** تأكد أن الفشل ليس من الفجوة الموثَّقة في رأس ملف الاختبارات — الرحلات مكتوبة لتُطابق كومة كاملة (واجهة + خلفية + SQLite)، وتعمل في مهمة `e2e` من CI عندما تكون الكومة مُشغَّلة كما في §5.

---

## 10. التعامل مع الأعطال (Troubleshooting)

| العَرَض | السَّبَب الجذري | الإجراء | إن لم يُجدِ |
|---|---|---|---|
| `sh: 1: vite: not found` أو `Cannot find package 'react'` | اعتماديات غير مُثبَّتة | `npm ci` (لا `npm install`؛ القفل هو المرجع) | احذف `node_modules` ثم `npm ci` |
| `error: externally-managed-environment` | PEP 668 على نظام مُدار | §3.1: venv ثم `pip install -e ".[test]"` | لا تستخدم `--break-system-packages` |
| `No module named pytest` / `ruff` / `mypy` | مجموعة `[test]` غير مُثبَّتة | `pip install -e ".[test]"` داخل الـ venv | تأكّد أن `bash scripts/check.sh` يستخدم نفس الـ venv (`PYTHON=…`) |
| `CHECK PASSED` لا يظهر، والفشل `Would reformat` | تنسيق ruff | `.venv/bin/python -m ruff format orchestrator tests/orchestrator` | لا تُعطِّل البوابة لتُخضرّها (`docs/SPEC.md §9`) |
| فشل mypy: `unused type: ignore` أو خطأ نوع | `mypy strict` على `orchestrator` | صلّح النوع؛ التزم بـ`from __future__ import annotations` | لا تُرخِ إعداد `strict` في `pyproject.toml` |
| `ManifestError: tasks[i].status: must be one of [...]` | حالة خارج العقد | استخدم `ready`, `in_progress`, `blocked`, `done`, `failed` فقط | العقد هو `docs/ORCHESTRATION.md` §3؛ لا تُوسّعه محليًا |
| `ManifestError: dependencies form a cycle` | رسم دائري في السجل | اكسر الحلقة ثم أعد التحقّق | الحلقة تتحكم بترتيب التنسيق، لا تُعطّل التدقيق |
| `ManifestError: unknown field(s) [...]` | حقل زائد على السجل | السجل **خمسة حقول لا أكثر** | احذف الحقول الإضافية |
| `ManifestError: cannot read manifest …` | ملف ناقص/JSON معطوب | `python -m json.tool tasks.json` لعزل الخطأ | تحقّق من الترميز UTF-8 |
| `/api/*` يرجع `500`/`ECONNREFUSED` في المتصفح | الخلفية مقلوعة أو `API_BASE_URL` خاطئ | `curl $API_BASE_URL/api/health`؛ أعيد تشغيل خادم التطوير بعد تصحيح المتغيّر | الهدف يُقرأ عند إقلاع Vite: **أعد التشغيل** لا تُعيد التحميل فقط |
| واجهة `/agents` تعرض «Failed to load agents» | نفس العطل السابق | هذا **السلوك الصحيح**: `AgentsPage` تعرض حالة خطأ بدل الانفجار | شغّل الخلفية أو اقبل الحالة في البيئة المحلية |
| `CORS` أو `404` على `/api/...` | استدعاء مباشر من مكوّن بدل العميل | أعد الطلب عبر `apiClient` في `frontend/src/api/client.ts` | الاختبار `no-direct-api-calls.test.ts` يمنع الدمج |
| `npx tsc --noEmit` يفشل على ملف اختبار | `noUnusedLocals/noUnusedParameters: true` | احذف المتغيّرات غير المستخدمة | لا تُرخِ صرامة `tsconfig.json` |
| الخادم لا يستجيب من وكيل المعاينة | ربط على `127.0.0.1` بدل `0.0.0.0` | تأكد أن `server.host: '0.0.0.0'` و`allowedHosts: true` باقيان في `vite.config.ts` | افحص `curl -v http://127.0.0.1:3000/` محليًا |
| `did not become ready at …` في CI | الخدمة ماتت عند الإقلاع | اقرأ آخر 40 سطرًا من `::group::backend log` / `frontend log` في السجل | استنسخ خط CI (npm ci + uvicorn + wait_http) محليًا |
| حاوية `frontend` تموت فور الإقلاع بـ`EACCES` على `vite.config.ts.timestamp-*.mjs` | مجلد العمل `/src` في الصورة مملوك لـroot و`vite` يكتب config المحوَّل بجانبه | تأكد أن الصورة تنفّذ `chown node:node /src` قبل `USER node` (وفحص العقد يحميه) | أعد البناء: `docker compose build frontend` ثم `up -d` |
| قاعدة بيانات فارغة بعد `alembic upgrade head` | مسار نسبي مختلف بين الخادم والمرحّل | استخدم مسارًا **مُطلقًا** في `NEXUS_DATABASE_URL` (نفس ما يفعله CI) | احذف ملف SQLite ثم أعد `alembic upgrade head` |
| `npx playwright test`: `browserType.launch: … executable doesn't exist` | متصفحات غير مثبَّتة | `npx playwright install --with-deps chromium` | تحقّق من صلاحيات الكتابة على مجلد تخزين المتصفحات المؤقت |
| فشل على `forbidOnly` في CI | `test.only` متروك | احذف `.only` | `npx playwright test --list` تُظهر ما سيُنتقى |
| «workflow file issue», صفر مهام | `hashFiles` في `if:` على مستوى المهمة، أو `if: -f <file>` | انقل الشرط إلى **الخطوة** بعد `checkout` | `node tests/ci/check-ci-workflow.mjs` يكشفها محليًا |
| PR بلا أي فحوصات | الملفات المُعدَّلة خارج مُرشِّح `paths:` | عاين `on.pull_request.paths` في `.github/workflows/ci.yml`؛ `workflow_dispatch` يُجبر التشغيل | — |
| طلب لا يُدمج برسالة `Pull Request is still a draft` | الفرع اكتملت مراجعته وبقي بصفة مسودة، وهو حاجز الدمج الافتراضي عند العاملين | حوِّله إلى جاهز للمراجعة: `gh pr ready <n>` ثم أخبر المدير؛ لا تُعدِل كودًا لهذا الغرض | لا تدمج بيدك ولا تُغيّر حالة الحماية — الدمج للمدير عند اخضرار CI (`AGENTS.md` §3) |
| تعارض دمج على `scripts/check.sh` | PR #6 يجلب بوابة شاملة لـ `apps/backend` | ابقِ نسخة PR #6 وتأكّد أن `python -m pytest tests/orchestrator` ضمن بوابة الاختبار عنده | التوجيه موثَّق في رأس الملف نفسه |
| تسرّب سرّي في سجل/ملف | قيمة مكتوبة بدل `env:VAR` | أزلها، أدر المفتاح، وسجّل الحادثة | لا تدمج أبدًا (`AGENTS.md` §4) |
| `docker compose config` يُفشل بالإقلاع بـ`required variable …` | أحد `POSTGRES_PASSWORD`/`NEXUS_JWT_SECRET`/`NEXUS_ENCRYPTION_KEY` غير مضبوط | وفّر القيمة من مدير أسرار/البيئة (§7.3)؛ للتشغيل المحلي `./scripts/docker-up.sh` يولدها عشوائيًا | لا تضع قيمة ثابتة في `docker-compose.yml` أو `.env.example` |
| مصافحة WebSocket تُرفَض (`4403`) بعد وضع الكومة خلف proxy | `NEXUS_ALLOWED_ORIGINS` لا يحتوي الأصل العام الفعلي | أضِف الأصل العام إلى القائمة وأعد تشغيل الكومة (§7.2) | القائمة لا تُشتق تلقائيًا من `Host` |
| الحاوية `backend` تموت عند الإقلاع بعد ترقية | ترحيل Alembic فاشل (المدخل يعمل `set -eu`) | اقرأ سجل الخلفية، وانفذ `alembic upgrade head` على نسخة مماثلة، ثم أصلح الترحيل (§7.5) | لا تُعطِّل الترحيل — التطبيق رفض الإقلاع ضد مخطط ناقص عمدًا |
| فحص الصحة لا يصل إلى `healthy` | الخدمة تموت أو الفحص يخطئ المسار | `docker compose ps` ثم `docker compose logs <خدمة>`؛ فحوص الصحة تستعلم `127.0.0.1` داخل الحاوية (§7.6) | لا تغيّر الفحص ليتجنب المنفذ الداخلي |
| `alembic downgrade -1` يفشل | بيانات تعتمد على المخطط الجديد أو ترحيل لا يدعم الإرجاع | أعِد الإرجاع من النسخة الاحتياطية بدل التراجع، واختبر التراجع على نسخة مماثلة (§7.5) | التراجع ليس بديلًا عن استعادة البيانات |
| استعادة من نسخة احتياطية لا تُكمل | النسخة غير متسقة أو لا تطابق إصدار المخطط | استخدم `pg_dump -Fc` + `pg_restore` على قاعددة فارغة، واختبر الاستعادة في بيئة معزولة (§7.4) | وجود نسخة احتياطية دون اختبار استعادة لا يثبت الاستمرارية |
| الجلسة لا تُجدَّد عبر HTTPS بعد وضع الكومة خلف proxy | cookie الجلسة لا يضبط `Secure` (قيد تطبيقي مُوثَّق) | عدّل التطبيق ليضبط `Secure` واختبر على HTTPS حقيقي قبل اعتماد الجلسات (§7.2/§7.6) | لا تعتمد على الوكيل وحده لإنهاء الجلسات |

### 10.1 مصفوفة إعادة التشغيل (Restart matrix)

| المكوّن | إعادة تشغيل آمنة | ما يجب فحصه بعدها |
|---|---|---|
| خادم Vite | ✅ ابدأه من جديد (`npm run dev`) | `curl -o /dev/null -w '%{http_code}' http://127.0.0.1:3000/` |
| الخلفية (uvicorn) | ✅ | `/api/health` ثم `/api/agents` عبر منفذ الواجهة |
| قاعدة SQLite المحلية | ✅ بعد نسخة احتياطية من الملف | `alembic current` يطابق `alembic heads` |
| PostgreSQL في كومة الحاويات | ✅ بعد نسخة احتياطية (`pg_dump -Fc`)؛ الإرجاع المخطط يتطلب موافقة وخطّة تغيير | `/api/health` يردّ `database: ok`، و`alembic current` يطابق الرأس (§7.4/§7.5) |
| سجل المهام (`tasks.json`) | ✅ أعد التحقّق فقط | `load_manifest` يمرّ |
| الجسر المحلي للمتصفح `[pending]` | إعادة التشغيل لا تُبطل القران المخزَّن | إن ضاع القران: أعد القران يدويًا كما يحدده الطور 1 |

---

## 11. سجل التحقّق من هذا الكتاب (commands actually run)

نُفِّذت على بيئة التسليم (Node 22.22.3 · Python 3.11.2 · بدون Docker) بعد تثبيت الاعتماديات:

| الفحص | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجودة | `bash scripts/check.sh` | ✅ `CHECK PASSED` — ruff نظيف، `89 files already formatted`، mypy `Success: no issues found in 60 source files`، `pytest`: **511 passed, 15 skipped, 4 xfailed** (بما فيها `tests/test_deployment_upgrade_rollback.py` و`tests/test_postgres_deployment.py`) |
| مسار الترقية/الإرجاع (SQLite) | `alembic upgrade head` → `downgrade base` → `upgrade head` + `downgrade -1` على قاعدة مؤقتة، و`tests/test_deployment_upgrade_rollback.py` | ✅ **نُفِّذ 2026-11-30**: بعد `upgrade head` يكون الإصدار عند الرأس مع الجداول الكاملة، وبعد `downgrade base` يبقى `alembic_version` فقط، وبعد `upgrade head` الثاني تعود 23 جدولًا؛ الاختباران يمران في بوابة `scripts/check.sh` (وهي تغطي `downgrade -1` أيضًا). على PostgreSQL تُنفَّذ الدورة نفسها في مهمة `check` من CI عبر `tests/test_postgres_parity.py` |
| نسخ/استعادة PostgreSQL (حقيقي) | `pg_dump -Fc` + `pg_restore` على PostgreSQL 16.2، و`tests/test_postgres_deployment.py` (عند ضبط `NEXUS_TEST_POSTGRES_URL`) | ✅ **نُفِّذ 2026-11-30**: أرشيف غير فارغ (52,027 بايت في التشغيل المرجعي)، واستعادة إلى قاعدة فارغة أعادت كل الصفوف (منظمة 1، مستخدم 1، عضوية 1، أداة 1) والمراجعة `0001_initial_schema`؛ بدون المتغير أو الأدوات تُتخطّى الفحوص بسبب مُسجَّل، وعند عدم تطابق إصدار الأداة مع الخادم تفشل برسالة إرشادية (لا تتخطّى) |
| ترقية قاعدة تحتوي بيانات (حقيقي) | `alembic upgrade head` على القاعدة المستعادة المُملوءة + إعادة تشغيله على قاعدة مُهاجَرة مُملوءة، و`tests/test_postgres_deployment.py` | ✅ **نُفِّذ 2026-11-30** على PostgreSQL 16.2: نجحت الترقية وبقي `alembic current` عند الرأس `0001_initial_schema (head)` مع بقاء الصفوف؛ وإعادة التشغيل كانت no-op حافظت على البيانات |
| TLS أمام الخلفية (حقيقي) | uvicorn بـ`--ssl-certfile`/`--ssl-keyfile` + `GET /api/health` عبر HTTPS، و`tests/test_postgres_deployment.py` | ✅ **نُفِّذ 2026-11-30**: ردّ `200` مع `status: ok`/`database: ok` عبر مصافحة TLSv1.3، والمنفذ رفض HTTP العادي؛ إنهاء TLS في وكيل خارجي أمام الكومة ما زال مسؤولية المشغّل (§7.2) |
| أنواع TS | `npx tsc --noEmit` | ✅ exit 0، لا مخرجات |
| اختبارات الوحدة | `npm test` | ✅ **89 passed** في 10 ملفات |
| مُدقّق ملف CI | `node tests/ci/check-ci-workflow.mjs` | ✅ **34 passed, 0 failed** (يشمل 4 فحوصات تُبقي بوابة الوثائق موصولة بمهمة `validate`) |
| مُدقّق الوثائق | `node tests/ci/check-delivery-docs.mjs` | ✅ **54 passed, 0 failed** — البنية، أوامر npm، وجود المسارات، المنافذ/الصحة/المتغيّرات، وتكوين الحاويات |
| تشغيل الواجهة | `npm run dev` | ✅ يخدم على `:3000` |
| الحاويات | `docker --version` | ⛔ غير متوفر في بيئة التسليم (Node 22.22.3 · Python 3.11.2) — لذلك **لم يُنفَّذ** `docker compose up` محليًا في هذا التسليم؛ الإقلاع وفحوص الصحة مُنفَّذان في CI (مهمة `containers`) والنتيجة تُقرأ من check runs للرأس لا من هذا السطر |
| إقلاع الكومة في CI | مهمة `containers` — `docker compose config` → `build` → `up -d` → انتظار `healthy` → `curl /api/health` | ✅ **نجحت** على رأس هذا التسليم: الصورتان تُبنَيان، والخدمات الثلاث `healthy`، و`/api/health` يردّ `status: ok` و`database: ok` مباشرة ومن خلال وكيل الواجهة، وPostgreSQL 16.16 بمخطط مُهاجَر (23 جدولًا في `public` مع `Running upgrade` في سجل الخلفية)، و`NEXUS_RUN_MIGRATIONS=0` يتخطى الترحيل فعلًا |
| أول تشغيلَين للحاويات في CI | نفس المهمة | ⛔ **أحمر ثم أخضر**: الأول فشل بعد بناء ناجح، والثاني فشل بـ`EACCES: permission denied, open '/src/vite.config.ts.timestamp-….mjs'` — لأن مجلد عمل صورة الواجهة كان مملوكًا لـroot. سبب العطل يظهر الآن في `::error::` annotations لنفس المهمة، فلا يُشخَّص بالتخمين |
| تكوين الحاويات (ثابت) | `python3 - <<'PY'` تحليل YAML + `tests/acceptance/test_container_config.py` | ✅ 32 فحصًا: الخدمات، المنافذ loopback-only، فحوص الصحة، `${VAR:?}` بلا أسرار، `.dockerignore` |
| بناء الإنتاج | `npm run build` | ✅ `✓ built in 140ms`؛ المخرجات `frontend/dist/index.html` + أصلَين (JS ‏216.72 kB، CSS ‏5.14 kB) |
| تقديم الأثر المبني | `npx vite preview` | ✅ `200` على `:4173` ويخدم `frontend/dist` مع `lang="ar" dir="rtl"` |
| الوكيل بدون خلفية | `curl http://127.0.0.1:3000/api/agents` | ⚠️ `500` مع `[vite] http proxy error: /api/agents` و`connect ECONNREFUSED 127.0.0.1:8000` في سجل المطوّر — **هذا هو سطر §10 الأول للأعطال، وهو متوقع** |
| إعادة الفحص على نسخة نظيفة | `git clone` للفرع ثم تشغيل المُدقِّقَين داخلها | ✅ 54 passed, 0 failed — يُثبت أن الفحص لا يعتمد على `node_modules` أو `.venv` أو مخرجات بناء محلية |

**ما لم يُتح فحصه هنا وبصراحة:** `docker compose up` و`docker compose config` (لا Docker في بيئة التسليم) — فُحِصا ثابتًا بـ YAML/اختبارات pytest ونُفِّذا فعليًا في مهمة `containers` من CI؛ والإرجاع عبر وسم الصورة، وتنفيذ `docker compose exec ... pg_dump` داخل حاوية `db` — لم تُنفَّذ في بيئة لا Docker فيها، وهي موثَّقة في §7 ومحدَّدة كفجوات في §6 أعلاه.
النسخ/الاستعادة الفعلية وترقية القاعدة المُملوءة ومسار التشفير للخلفية نُفِّذت على PostgreSQL 16.2 حقيقي كما في الصفوف أعلاه، لكن ادّعاء خُضرة الإرجاع بالوسوم أو الوكيل الخارجي محليًا يكون كذبًا. الفجوات مسجَّلة في §6 أعلاه وفي §4.4 و§6 من `docs/DELIVERY.md`.

---

## 12. حدود التشغيل المعروفة (Known operational limits)

1. **وضع «خادم واحد» متوفر عبر الحاويات فقط:** `docker compose up -d` يرفع الواجهة والخلفية وPostgreSQL بأمر واحد (§6)، بينما المسار المباشر بلا Docker يبقى إدارتَين منفصلتين لعمليتَين؛ ولا سكربت موحَّد في `package.json` يجمعهما، وغلاف Electron ما زال `[pending]`.
2. **إشراف محدود على الحاويات فقط:** كل خدمة في `docker-compose.yml` تُعرِّف `restart: unless-stopped` (تعيد التشغيل تلقائيًا بعد توقف غير مقصود)، لكن لا يوجد إشراف خدمة ذاتي على المضيف ولا مُجمِّع سجلات ولا إعادة تشغيل محصَّنة — `docs/SPEC.md §13.3` يطلبها للتشغيل غير المراقَب ولم تُبنَ.
3. **مفتاح الإيقاف القسري (kill switch) وصندوق الموافقات وصلاحيات RBAC** موصوفة في `docs/SPEC.md` ولم تُنفَّذ؛ لا تُعَدَّل أي سياسة تشغيل على افتراض أنها موجودة.
4. **وثائق الحالة مُسلَّمة:** `docs/IMPLEMENTATION_STATUS.md` و`docs/DEVELOPMENT_LOG.md` موجودتان في الشجرة وتُحدَّثان مع كل دفع (`docs/SPEC.md §11`): استعملهما للحالة الحالية، ولا تعتمد `docs/DELIVERY.md` كمرجع للحالة.
5. **التوثيق الآن هو المرجع للجودة، لا العكس:** إن ظهر تعارض بين هذا الكتاب والكود فالأمر الصحيح هو **تعديل الوثيقة مع إضافة حالة في `tests/ci/check-delivery-docs.mjs` تمنع العود**، لا حذف الفحص.

## 13. مسار التصعيد (Escalation)

1. اعزل العطل بأصغر فحص من §10 (command-level)، ولا تُوسّع النطاق.
2. أعِد إنتاجه بأمر CI نفسه — الخطأ الذي لا يُستنسخ محليًا هو خطأ بيئة لا خطأ كود.
3. بعد ثلاث محاولات إصلاح صادقة على نفس الفشل: **توقف وسجِّل** (المحاولة، الفشل، الخيارات، التوصية) — وفق `docs/SPEC.md §1.3`.
4. لا تُعطِّل اختبارًا ولا تُرخِّ عقدة أي بوابة ليخضرّ البناء؛ ولا تدمج الـ PR بيدك (`AGENTS.md` §3).
