# كتاب التشغيل — NEXUS AGENT OS / Operations Runbook

> **تنبيه تحديث الحالة (2026-11-29):** متن هذا الكتاب وجداوله سجلّ snapshot أقدم، وبعض الصفوف تصف backend بأنه غير مسلَّم رغم وجوده في الشجرة الحالية. تعليمات التشغيل القديمة لم تُراجع بالكامل في هذه المهمة؛ استخدم `docs/INSTALL.md` للتثبيت، و`docs/DEVELOPMENT.md` للتطوير، و`docs/DEPLOYMENT.md` للنشر، و`docs/IMPLEMENTATION_STATUS.md` للحالة الحالية. لا تنقل أرقام الاختبارات/CI القديمة هنا إلى تقرير جديد. هذا التنبيه مؤقت حتى مراجعة الكتاب كاملًا.

| | |
|---|---|
| **المسار (Path)** | `docs/RUNBOOK.md` |
| **الإصدار (Version)** | 1.0 — يصف الحالة `fd2ad42` من `main` + شريحة الوثائق هذه |
| **النطاق (Scope)** | النظام المتكامل كما هو موجود فعليًا في هذا المستودع: شريحة الواجهة الأمامية + محرّك سجل المهام + بوابة الجودة + خط CI |
| **مرجعية عليا (Upstream spec)** | `docs/SPEC.md` (§9 بوابة الجودة، §10 تخطيط المستودع، §11 الوثائق المطلوبة) |
| **العقود (Contracts)** | `docs/API.md` (عقد REST للواجهة) · `docs/ORCHESTRATION.md` (عقد سجل المهام) |
| **وثيقة التسليم الشقيقة** | `docs/DELIVERY.md` |

> **دليل العلامات (legend).**
> `[pending]` = المسار أو القدرة مذكوران للمرجعية المعمارية، **ولم يُسلَّما بعد** في هذا المستودع. لا يُعدّ أي أمر تشغيل جاهزًا ما لم يَرِد بدونه.
> كل أمر في هذا الكتاب نُفِّذ فعلًا أثناء إعداد التسليم، ونتيجته مسجّلة في §10.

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
| حزمة اختبارات E2E للرحلات | `tests/e2e/spec_journeys.spec.ts` | ⚠️ مكتوبة، **غير قابلة للتشغيل** (تتطلب خلفية لم تُسلَّم) | `npx playwright test` بعد تشغيل الكومة |
| الخلفية (FastAPI) و`backend/app/main.py` | — | `[pending]` غير مسلَّم | انظر §5 |
| الجسر المحلي للمتصفح `integrations/browser-bridge/` | — | `[pending]` غير مسلَّم | انظر §5 |
| تكوين الحاويات (compose + Dockerfiles) | `docker-compose.yml` · `infrastructure/docker/` · `.dockerignore` · `.env.example` | ✅ مسلَّم (تحقّق في مهمة `containers` من CI) | `docker compose up -d` — انظر §6 |

**خلاصة التشغيل:** التكامل الموجود هو: **واجهة + خلفية FastAPI + عقد REST وسجل المهام + بوابة جودة + CI**، وقد أضاف `AATM-cd55e4a7` كومة حاويات محلية (واجهة + خلفية + PostgreSQL 16 + فحوص صحة) تُشغَّل من §6. التشغيل المحلي بدون Docker يبقى المسار المرجعي للتطوير (§3 و§5). الجسر المحلي للمتصفح ما زال `[pending]`، لذلك لا تُشغَّل رحلة المتصفح الكاملة في الحاويات بعد.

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

- **Docker Engine + Docker Compose v2: مطلوبان فقط لوضع الحاويات (§6)**، وغير مطلوبَين للمسار المباشر (§3/§5). `docs/SPEC.md §1.1` يُلزم بتسجيل توفّر Docker في كل جلسة؛ سجّله: **غير متوفر في بيئة التسليم لهذه الجلسة**، لذلك نُفِّد إقلاع الكومة وفحوص صحتها في مهمة `containers` من `.github/workflows/ci.yml` (سجلّ الفحص في §10) لا على جهاز المطوّر. غياب Docker على المُضيف لا يُعطِّل بوابة الجودة.
- **PostgreSQL**: غير مطلوبة للمسار المباشر — الخطة المعيارية المحلية هي SQLite (WAL) وفق `docs/SPEC.md §4.2` — لكنها **خدمة مُسلَّمة داخل كومة الحاويات** (§6) لأن المواصفة تُلزم PostgreSQL للنشر متعدد المستخدمين؛ الترحيلات تُطبَّق آليًا في `entrypoint` الخلفية. **Redis / RabbitMQ**: غير مطلوبة ولا مُهيَّأة (الطابور والناقل داخل العملية).
- **متصفحات Playwright**: لازمة فقط لتشغيل رحلات E2E (§8) `npx playwright install --with-deps chromium`، وهي **لا تعمل الآن** لافتقارها إلى الخلفية.

### 2.3 متغيّرات البيئة

لا يقرأ أي كود مسلَّم متغيّرات بيئة إلزامية: التشغيل المحلي للواجهة يعمل بقيمه الافتراضية. المتغيّرات التالية يفرضها **خط CI** وستلزم الخلفية عند تسليمها `[pending]`؛ مذكورة هنا لأنها جزء من تعريف «جاهزية التشغيل»:

| المتغيّر | قيمته في CI | الاستخدام | إلزاميته الآن |
|---|---|---|---|
| `API_BASE_URL` | `http://127.0.0.1:8000` | أصل الخلفية: هدف وكيل Vite في `vite.config.ts` وأصل `request.fetch` في الاختبارات | اختيارية (لها قيمة افتراضية) |
| `PLAYWRIGHT_BASE_URL` | `http://127.0.0.1:3000` | أصل الواجهة الذي تقاد عليه الرحلات | اختيارية |
| `NEXUS_DATABASE_URL` | `sqlite+aiosqlite:////tmp/nexus_ci.db` | مسار SQLite **مُطلق** لتتطابق ترحيلات Alembic مع تشغيل uvicorn | مطلوبة عند تسليم الخلفية `[pending]` |
| `NEXUS_JWT_SECRET` | قيمة مؤقَّتة صالحة للـ runner فقط | توقيع الجلسات | مطلوبة عند تسليم الخلفية `[pending]` |
| `NEXUS_ENCRYPTION_KEY` | قيمة مؤقَّتة صالحة للـ runner فقط | تشفير الأسرار في الحالة الراكدة | مطلوبة عند تسليم الخلفية `[pending]` |
| `NEXUS_ALLOWED_ORIGINS` | `http://127.0.0.1:3000,http://localhost:3000` (مهمة `containers`) | قائمة Origins المسموح بها في مصافحة WebSocket والجسر | مطلوبة في الحاويات: تُمرَّر من `.env`، وتُضاف إليها أصول الوصول الفعلية |
| `NEXUS_ENV` | `production` (مهمة `containers`) | وسم البيئة الذي يقرأه `get_settings()`؛ يُميِّز كومة النشر عن وضع التطوير | اختيارية (افتراضي `development`) |

> **قاعدة أسرار صارمة (`AGENTS.md` §4).** لا يُلتزم أي `.env` ولا أي مفتاح حقيقي. قيم CI مُخصَّصة للـ runner المؤقَّت ولا تصلح للإنتاج (المُصرَّح بذلك في تعليق الملف نفسه: «throwaway runner values, not real credentials»). ملف القالب `.env.example` **مُسلَّم** في جذر المستودع مع كومة الحاويات (§6): مفتاحان فارغان يُجبران `docker compose` على الرفض، و`.env` نفسه مُستثنى في `.gitignore` و`.dockerignore` معًا فلا يُلتزم ولا يدخل الصورة. لا تُضع فيه قيمة حقيقية ثم ترفعها: القالب وحده المتتبَّع.

---

## 3. خطوات التشغيل — المسار المُختبَر (الواجهة + بوابة الجودة)

هذا هو **المسار الوحيد القابل للتنفيذ بالكامل اليوم**. كل أمر نجح فعليًا (انظر §10).

```bash
# 0) من جذر المستودع
git status --porcelain            # يجب أن يكون نظيفًا قبل التشغيل

# 1) اعتماديات Node (تُثبَّت من package-lock.json فقط)
npm ci

# 2) بوابة الجودة Python (ruff + mypy + pytest) — انظر §3.1 عند وجود PEP 668
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[test]"
bash scripts/check.sh             # المطلوب: السطر الأخير "CHECK PASSED"

# 3) البوابتان الأخريان
npx tsc --noEmit                  # لا مخرجات = نجاح
npm test                          # vitest run

# 3.b) بوابة تدقيق الاعتماديات (تفشل عند أي ثغرة critical/high جديدة)
npm ci                            # مطلوب: npm audit يقرأ الشجرة المثبَّتة، وبدونها يعطي 0 دائمًا
bash scripts/dependency-audit.sh  # يطبع verdict: PASS/FAIL ويكتب build/dependency-audit/report.{json,md}

# 4) تشغيل الواجهة للتنمية
npm run dev                       # يستمع على 0.0.0.0:3000  (root = frontend/)
```

**التحقّق البصري بعد الخطوة 4:** افتح `/` → تظهر «Command Center» مع رابطَين (Chat / Agents)؛ و`/chat` و`/agents` تعرضان حالة تحميل ثم حالة خطأ نظيفة إن لم تكن الخلفية تعمل (الطلب يرجع `500` من وكيل Vite مع `ECONNREFUSED 127.0.0.1:8000` في سجل المطوّر). هذا **سلوك مُتوقَّع ومُختبَر** — لا عطل؛ انظر §9 و§10.

### 3.1 بيئة Python مُدارة خارجيًا (PEP 668)

على أوبونتو/ديبيان الحديث يفشل `pip install` مباشرةً بـ `error: externally-managed-environment`. الحل المعتمد (وهو ما يفعله CI ببيئة نظيفة):

```bash
python3 -m venv .venv && .venv/bin/python -m pip install -e ".[test]"
bash scripts/check.sh          # يكتشف .venv/bin/python تلقائيًا ويستخدمه
```

`scripts/check.sh` يلتقط `.venv/bin/python` تلقائيًا إن وُجد؛ ويمكن تجاوز المفسّر صراحةً بـ `PYTHON=<path> bash scripts/check.sh`.

### 3.2 أوضاع بوابة الجودة (تشخيص أسرع)

```bash
bash scripts/check.sh style    # ruff check + ruff format --check فقط
bash scripts/check.sh types    # mypy (strict) على orchestrator فقط
bash scripts/check.sh tests    # pytest tests/orchestrator -q فقط
bash scripts/check.sh audit    # تدقيق الاعتماديات فقط (npm audit + pip-audit)
bash scripts/check.sh bogus    # usage + exit 2  (سلوك مقصود)
```

**بوابة تدقيق الاعتماديات (AATM-c8ad7611):** `scripts/dependency_audit.py` يشغّل `npm audit` على `package-lock.json` و`pip-audit` على مجموعة متطلبات `pyproject.toml` (بما فيها `[build-system].requires`). تفشل البوابة (exit 1) عند أي ثغرة npm بدرجة **critical** أو **high**، أو أي نتيجة `pip-audit` غير مغطاة بقيد حيّ في `tests/ci/dependency-audit-baseline.json` (و`pip-audit` بلا حقل خطورة لذا تُعامَل نتيجته كحاجزة). تفشل أيضًا (exit 2) إن تعذّر تشغيل التدقيق — لا نجاح صامت. تفاصيل الحالة قبل/بعد في `docs/DEPENDENCY_AUDIT.md §5` (الواجهة الأمامية) و§9 (الخلفية والبوابة).

> **قيد معروف:** نصف npm في هذه البوابة يقرأ `node_modules`. على شجرة غير مثبَّتة يعيد `npm audit` صفر ثغرات دون فحص فعلي، فالبوابة تطبع تحذيرًا صريحًا (`NOTE: node_modules is absent…`) ولا تدّعي نجاحًا صامتًا. الكشف الفعلي يُثبت في مهمة `dependencies` من CI لأنها تشغّل `npm ci` قبل البوابة. للعمل دون شبكة: `SKIP_AUDIT=1 bash scripts/check.sh`.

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

`tasks.json` **ملف تشغيلي لمُدخِل النظام**، ليس مُستودَعًا في git؛ النموذج الكامل في `docs/ORCHESTRATION.md` §5. أي انحراف عن العقد يرفع `ManifestError` باسم المهمة/الحقل المعطوب — رسائله مفصَّلة في §9 (أسطر `ManifestError`).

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

> **الحالة:** غير مكتمل اليوم — شريحة الخلفية غير مسلَّمة. الأوامر أدناه هي **نفسها** التي ينفذها CI حرفيًا في مهمة `e2e`، ومُوثَّقة لتكون جاهزة بدون تعديل عند تسليم الخلفية.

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

**طريقة التشغيل (نفسها في §6 من `docs/DEPLOYMENT.md`):**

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
- ⛔ **غير مُتحقَّق منه:** `alembic downgrade -1` على PostgreSQL (يتطلب مرحلَين؛ مُدرج كثغر في §4.4 من `docs/DELIVERY.md`)، وحجم احتياطي/استعادة مُجرَّب، وTLS، وسجل صور (registry) وتوقيع. كل ادّعاء بإحداها كذب.
- ⛔ **الطور 5 من `docs/SPEC.md` (sandbox العزل) ما زال غير مُسلَّم**: الحاويات هنا تُشغّل الكومة، لا تُعزل تنفيذ وكلاء. إن لم يكن Docker متوفرًا على المُضيف تُبلَّغ تلك المرحلة كـ **blocked** ولا تُزيَّف (`docs/SPEC.md §6 Phase 5 DoD`).

**متى تُستعمل الحاويات ومتى لا:** وضع `vite preview` يخدم أثرًا ثابتًا عبر خادم معاينة Vite — صالح للمحاكاة المحلية والاستعراض، وليس خادم إنتاج مُقوَّى (لا TLS، لا ضغط، لا تحديد معدّل). النشر الحقيقي يتطلب خادمًا ثابتًا مُدَارًا أو CDN أمام TLS، وهو ما زال `[pending]`.

## 7. خط النشر: ما الذي يفحصه وما الذي يُتوقَّع منه

مهام `.github/workflows/ci.yml`، بشروطها الفعلية:

| المهمة | تعمل دائمًا؟ | البوابة | متى تُعطَّل (skip) |
|---|---|---|---|
| `validate` | ✅ دائمًا | `node tests/ci/check-ci-workflow.mjs` ثم `node tests/ci/check-delivery-docs.mjs` | لا تُعطَّل: بلا اعتماديات، Node built-ins فقط |
| `typecheck` | ✅ | `npm ci` + `npx tsc --noEmit` | الخطوات مُقيَّدة بـ `hashFiles('tsconfig.json')` |
| `check` | ✅ | `pip install -e ".[test]"` + `bash scripts/check.sh` (يشمل الآن بوابة تدقيق الاعتماديات) | مُقيَّدة بـ `hashFiles('scripts/check.sh')` |
| `dependencies` | ✅ | `pip install pip-audit` + `npm ci` + `bash scripts/dependency-audit.sh` ثم رفع `build/dependency-audit/` كأثر | مُقيَّدة بـ `hashFiles('scripts/dependency_audit.py')` / `package-lock.json`; ترفع الأثر دائمًا (`always()`) |
| `e2e` | ✅ (تنتظر `typecheck`) | detect → `npm ci` → تثبيت الخلفية → `playwright install` → `alembic upgrade head` → إقلاع الكومة + `npx playwright test` | **كل خطوة مُقيَّدة داخل الخطوة** بـ `steps.detect.outputs.*` |

**نقطتان تشخيصيتان حاسمتان:**

1. **CI أخضر مع e2e «فارغة» هو الوضع الصحيح اليوم.** `backend_present=false` (لا يوجد `backend/app/main.py`) `[pending]`، فتُتخطَّى خطوات المتصفح/الإقلاع بهدوء. لا تفتش عن «رحلة E2E» في تقرير PR: هي غير مفعّلة، لا فاشلة.
2. **شرط وجود `hashFiles` على الخطوة لا على المهمة.** وضع `hashFiles(...)` في `if:` على مستوى **المهمة** يجعل GitHub يرفض **الملف كله** (“workflow file issue”, صفر مهام). `tests/ci/check-ci-workflow.mjs` يمنع هذا آليًا.

دمج الـ PR: وفق `AGENTS.md` §3 — المدير (Project Director) يدمج عند اخضرار CI على commit الرأس بالضبط، ويتوقف لصاحب المشروع فقط عند CI أحمر/معلّق، أو تعارض دمج، أو سرّ مسرَّب/عمل تدميري. لا تُعطَّل حماية الفرع ولا يُدفَع قسرًا (force-push).

---

## 8. تشغيل رحلات E2E (عند توفّر الكومة كاملة)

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

**قبل رفع أي عطل على E2E:** تأكد أن الفشل ليس من الفجوة الموثَّقة في رأس ملف الاختبارات — الرحلات مكتوبة لتُطابق كومة كاملة، و`tests/e2e/spec_journeys.spec.ts` ينص صراحةً على أن المستودع لا يوفّر الخلفية بعد `[pending]`.

---

## 9. التعامل مع الأعطال (Troubleshooting)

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

### 9.1 مصفوفة إعادة التشغيل (Restart matrix)

| المكوّن | إعادة تشغيل آمنة | ما يجب فحصه بعدها |
|---|---|---|
| خادم Vite | ✅ ابدأه من جديد (`npm run dev`) | `curl -o /dev/null -w '%{http_code}' http://127.0.0.1:3000/` |
| الخلفية (uvicorn) عند تسليمها | ✅ | `/api/health` ثم `/api/agents` عبر منفذ الواجهة |
| قاعدة SQLite المحلية | ✅ بعد نسخة احتياطية من الملف | `alembic current` يطابق `alembic heads` |
| سجل المهام (`tasks.json`) | ✅ أعد التحقّق فقط | `load_manifest` يمرّ |
| الجسر المحلي للمتصفح `[pending]` | إعادة التشغيل لا تُبطل القران المخزَّن | إن ضاع القران: أعد القران يدويًا كما يحدده الطور 1 |

---

## 10. سجل التحقّق من هذا الكتاب (commands actually run)

نُفِّذت على بيئة التسليم (Node 22.22.3 · Python 3.11.2 · بدون Docker) بعد تثبيت الاعتماديات:

| الفحص | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجودة | `bash scripts/check.sh` | ✅ `CHECK PASSED` — ruff نظيف، `3 files already formatted`، mypy `Success: no issues found in 2 source files`، `pytest`: **46 passed** |
| أنواع TS | `npx tsc --noEmit` | ✅ exit 0، لا مخرجات |
| اختبارات الوحدة | `npm test` | ✅ **21 passed** في 5 ملفات |
| مُدقّق ملف CI | `node tests/ci/check-ci-workflow.mjs` | ✅ **31 passed, 0 failed** (يشمل 4 فحوصات تُبقي بوابة الوثائق موصولة بمهمة `validate`) |
| مُدقّق الوثائق | `node tests/ci/check-delivery-docs.mjs` | ✅ **60 passed, 0 failed** — البنية، أوامر npm، وجود المسارات، المنافذ/الصحة/المتغيّرات، وتكوين الحاويات |
| تشغيل الواجهة | `npm run dev` | ✅ يخدم على `:3000` |
| الحاويات | `docker --version` | ⛔ غير متوفر في بيئة التسليم (Node 22.22.3 · Python 3.11.2) — لذلك **لم يُنفَّذ** `docker compose up` محليًا في هذا التسليم؛ الإقلاع وفحوص الصحة مُنفَّذان في CI (مهمة `containers`) والنتيجة تُقرأ من check runs للرأس لا من هذا السطر |
| إقلاع الكومة في CI | مهمة `containers` — `docker compose config` → `build` → `up -d` → انتظار `healthy` → `curl /api/health` | ✅ **نجحت** على رأس هذا التسليم: الصورتان تُبنَيان، والخدمات الثلاث `healthy`، و`/api/health` يردّ `status: ok` و`database: ok` مباشرة ومن خلال وكيل الواجهة، وPostgreSQL 16.16 بمخطط مُهاجَر (23 جدولًا في `public` مع `Running upgrade` في سجل الخلفية)، و`NEXUS_RUN_MIGRATIONS=0` يتخطى الترحيل فعلًا |
| أول تشغيلَين للحاويات في CI | نفس المهمة | ⛔ **أحمر ثم أخضر**: الأول فشل بعد بناء ناجح، والثاني فشل بـ`EACCES: permission denied, open '/src/vite.config.ts.timestamp-….mjs'` — لأن مجلد عمل صورة الواجهة كان مملوكًا لـroot. سبب العطل يظهر الآن في `::error::` annotations لنفس المهمة، فلا يُشخَّص بالتخمين |
| تكوين الحاويات (ثابت) | `python3 - <<'PY'` تحليل YAML + `tests/acceptance/test_container_config.py` | ✅ 32 فحصًا: الخدمات، المنافذ loopback-only، فحوص الصحة، `${VAR:?}` بلا أسرار، `.dockerignore` |
| بناء الإنتاج | `npm run build` | ✅ `✓ 37 modules transformed`؛ المخرجات `frontend/dist/index.html` + أصلَين (JS ‏173.51 kB، CSS ‏1.30 kB) |
| تقديم الأثر المبني | `npx vite preview` | ✅ `200` على `:4173` ويخدم `frontend/dist` مع `lang="ar" dir="rtl"` |
| الوكيل بدون خلفية | `curl http://127.0.0.1:3000/api/agents` | ⚠️ `500` مع `[vite] http proxy error: /api/agents` و`connect ECONNREFUSED 127.0.0.1:8000` في سجل المطوّر — **هذا هو سطر §9 الأول للأعطال، وهو متوقع** |
| إعادة الفحص على نسخة نظيفة | `git clone` للفرع ثم تشغيل المُدقِّقَين داخلها | ✅ 60 passed, 0 failed — يُثبت أن الفحص لا يعتمد على `node_modules` أو `.venv` أو مخرجات بناء محلية |

**ما لم يُتح فحصه هنا وبصراحة:** `docker compose up` و`docker compose config` (لا Docker في بيئة التسليم) — فُحِصا ثابتًا بـ YAML/اختبارات pytest ونُفِّذا فعليًا في مهمة `containers` من CI؛ و`alembic downgrade -1` على PostgreSQL لم يُنفَّذ مطلقًا. ادّعاء خُضرة أيٍّ منها محليًا يكون كذبًا. الفجوات مسجَّلة في §6 أعلاه وفي §4.4 و§6 من `docs/DELIVERY.md`.

---

## 11. حدود التشغيل المعروفة (Known operational limits)

1. **وضع «خادم واحد» متوفر عبر الحاويات فقط:** `docker compose up -d` يرفع الواجهة والخلفية وPostgreSQL بأمر واحد (§6)، بينما المسار المباشر بلا Docker يبقى إدارتَين منفصلتين لعمليتَين؛ ولا سكربت موحَّد في `package.json` يجمعهما، وغلاف Electron ما زال `[pending]`.
2. **لا إشراف ذاتي (supervision) ولا إعادة تشغيل تلقائية:** `docs/SPEC.md §13.3` يطلبها للتشغيل غير المراقَب؛ لم تُبنَ.
3. **مفتاح الإيقاف القسري (kill switch) وصندوق الموافقات وصلاحيات RBAC** موصوفة في `docs/SPEC.md` ولم تُنفَّذ؛ لا تُعَدَّل أي سياسة تشغيل على افتراض أنها موجودة.
4. **`docs/IMPLEMENTATION_STATUS.md` و`docs/DEVELOPMENT_LOG.md` غير مسلَّمتَين** `[pending]` رغم أن `docs/SPEC.md §11` يطلبهما: فلا تُحدِّثهما، بل اجعل `docs/DELIVERY.md` §2 هو المرجع إلى أن تُسلَّما.
5. **التوثيق الآن هو المرجع للجودة، لا العكس:** إن ظهر تعارض بين هذا الكتاب والكود فالأمر الصحيح هو **تعديل الوثيقة مع إضافة حالة في `tests/ci/check-delivery-docs.mjs` تمنع العود**، لا حذف الفحص.

## 12. مسار التصعيد (Escalation)

1. اعزل العطل بأصغر فحص من §9 (command-level)، ولا تُوسّع النطاق.
2. أعِد إنتاجه بأمر CI نفسه — الخطأ الذي لا يُستنسخ محليًا هو خطأ بيئة لا خطأ كود.
3. بعد ثلاث محاولات إصلاح صادقة على نفس الفشل: **توقف وسجِّل** (المحاولة، الفشل، الخيارات، التوصية) — وفق `docs/SPEC.md §1.3`.
4. لا تُعطِّل اختبارًا ولا تُرخِّ عقدة أي بوابة ليخضرّ البناء؛ ولا تدمج الـ PR بيدك (`AGENTS.md` §3).
