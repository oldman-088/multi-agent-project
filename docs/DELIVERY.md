# وثيقة التسليم — NEXUS AGENT OS / Delivery Document

| | |
|---|---|
| **المسار (Path)** | `docs/DELIVERY.md` |
| **المشروع** | `nexus-agent-os` (المستودع `oldman-088/multi-agent-project`) · الإصدار `0.1.0` |
| **المهمة** | `AATM-069b35f2-4086-49aa-89ed-aa86cacfa76e` — تحديث وثائق التسليم النهائية مع فحص شامل |
| **امتداد تسليم سابق** | تبني على `docs/DELIVERY.md` الذي سلّمته المهمة `AATM-24930b64-b032-4d0c-aefe-0bc279492d99` (PR #20) — لكنها **تستبدل محتواه** لأن جداوله أصبحت مضلِّلة |
| **الأساس** | `bc299a42db4240c4a43e2cc0f31e663dc51713dc` من `main` (= رأس `origin/main` لحظة القياس) |
| **الفرع** | `arena/0c8f6464-multi-agent-project` → pull request إلى `main` |
| **الوثائق الشقيقة** | `docs/RUNBOOK.md` (التشغيل والأعطال) · `docs/IMPLEMENTATION_STATUS.md` (حالة كل مكوّن) · `docs/PROGRESS_REPORT.md` (النسب) · `docs/DEPLOYMENT.md` (النشر) |
| **نطاق التسليم** | تحديث وثائقي فقط: لا كود إنتاجي جديد ولا ميزة جديدة. **التغيير الكودي الوحيد** هو إعادة توليد عقد OpenAPI (بيانات مُولَّدة من الكود نفسه) وإزالة تجميد بوابة التقرير على لقطة واحدة. |

> **دليل العلامات:** `[pending]` = مذكور للمرجعية ولم يُسلَّم بعد في هذا المستودع. الحالات المعتمدة: **Complete** (مُنفَّذ + مُختبَر + يمرّ البوابة على الرأس الحالي) · **Partial** (مُنفَّذ مع حد مذكور صراحة) · **Not started** · **Blocked**.
>
> **تعريف «الرأس الحالي»** في كل الأرقام أدناه: `bc299a42…` + تعديلات هذا الفرع. إن قرأت هذه الوثيقة على رأس أحدث، فالأرقام لقطة مؤرخة **2026-12-01**، والمصدر الجاري هو `docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md` (كلاهما مُحكوم ببوابة آلية).

> **إخلاء مسؤولية تحريري:** اللقطات السابقة من هذه الوثيقة كانت تصف المستودع بأن `backend/` غير موجود وأن 15 وثيقة `[pending]` — وهذا **لم يعد صحيحًا** منذ PR #21/#22/#23. أُعيد بناء الوثيقة بالكامل؛ لم يُحفظ أي جدول تاريخي منها لأن كل جدول كان يحمل ادعاءً باطلًا. تاريخ التغييرات في `docs/DEVELOPMENT_LOG.md`.

---

## 1. ملخّص التسليم (Executive summary)

المشروع **ليس** مشروعًا فارغًا ولا نموذجًا أوليًا: النواة الخلفية (FastAPI + SQLAlchemy/Alembic + WebSocket)، والواجهة (React/Vite بثلاث لغات وRTL/LTR)، وجسر المتصفح المحلي (loopback فقط)، والمستخدم النصي، ومحرك التنسيق (DAG + جدولة بلا تعارض)، وكومة حاويات محلية، وخط CI بسبع وظائف — **كلها موجودة في الشجرة**. `789` اختبار بايثون و`141` اختبار واجهة و`155` اختبار userscript تمرّ محليًا على هذا الرأس.

لكن التسليم **ليس** شهادة جاهزية إنتاجية، ولا شهادة خضرة CI كاملة. الحقائق الثلاث التي يجب أن تُقرأ مع كل رقم أدناه:

1. **وظيفتان من سبع في CI حمراوان على رأس القياس.** إحداهما (`check`) أُصلحت في هذا الفرع بسببين حقيقيين كشفهما التشغيل (عقد OpenAPI متقادم، ثم تبعية `psycopg` ناقصة)؛ والأخرى (`e2e`) **ما زالت حمراء** بعيب منتج في الرحلة 11 لم تُصلحه هذه المهمة (التفصيل §7.2).
2. **النشر الإنتاجي غير منفَّذ.** الكومة الحاوية محلية ومُختبَرة في CI، لكن لا TLS، ولا سجل صور، ولا نسخ احتياطي مُجرَّب، ولا `downgrade -1` على PostgreSQL.
3. **حلقة الفريق البرمجي الكاملة (worktree → draft PR → دمج بموافقة بشرية) غير منفَّذة.** محرك التنسيق والجدولة مُختبَران، لكنهما لا ينشئان PR ولا يدمجان.

| البند | العدد | الحالة |
|---|---|---|
| شرائح `docs/IMPLEMENTATION_STATUS.md` §1 | 24 صفًّا: 11 `Complete` · 10 `Partial` · 3 `Not started` | 76% مرجَّح |
| وثائق §2 | 9 صفوف: 9 `Complete` | 100% |
| مراحل `docs/SPEC.md` §6 | 8: 6 `Partial` · 1 `Not started` · 1 `Blocked` | 38% |
| مصفوفة القبول `docs/ACCEPTANCE.md` §2+§3 | 27 صفًّا | 94% |
| طلبات السحب | 45 مدمجة · 6 مفتوحة (من 51) | — |
| سجل المهام `docs/ORCHESTRATION.md` §5.1 | 18 سجلًا: 1 `done` · 1 `in_progress` · 16 `ready` | متأخر بشدة (§7.4) |

---

## 2. القطع المنجزة (Delivered pieces)

كل سطر أدناه له **دليل قابل للتكرار** — أمر أو ملف أو نتيجة CI — لا مجرد ادعاء.

| # | القطعة | المسارات | الدليل القابل للتكرار | الحالة |
|---|---|---|---|---|
| 1 | المواصفة المرجعية | `docs/SPEC.md` | §§0–14 + ملحق A؛ مرجع لكل بوابة | Complete |
| 2 | الواجهة الخلفية FastAPI + `/api/health` | `backend/app/main.py`, `backend/app/api/` | `tests/acceptance/`, `tests/test_spec_conformance.py`؛ `curl $API_BASE_URL/api/health` | Complete |
| 3 | المصادقة والجلسات وRBAC | `backend/app/api/routes_auth.py`, `backend/app/api/deps.py`, `backend/app/core/security.py` | `tests/test_spec_conformance.py` (401/403 وعزل المنظمات) | Complete |
| 4 | قاعدة البيانات والترحيلات | `backend/app/core/db.py`, `backend/alembic/` | `tests/test_deployment_upgrade_rollback.py` (دورة `upgrade head → downgrade base → upgrade head` + `downgrade -1`) | Complete |
| 5 | تكافؤ PostgreSQL 16 | `backend/alembic/env.py`, `tests/test_postgres_parity.py` | مهمة `check` في CI (مع `NEXUS_TEST_POSTGRES_URL` وخدمة `postgres`): مقارنة المخطط بـORM وبـSQLite | Partial — لا نشر إنتاجي |
| 6 | التشغيلات والأحداث وWebSocket | `backend/app/api/routes/events.py`, `backend/app/api/routes_runs.py`, `backend/app/events/bus.py` | `tests/acceptance/`؛ `@application.websocket("/ws/runs/{run_id}")` في `backend/app/main.py` | Partial — fan-out داخل العملية |
| 7 | المحرك التنفيذي ReAct والأدوات | `backend/app/runtimes/native_react.py`, `backend/app/tools/gateway.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | Complete |
| 8 | إيقاف الطوارئ | `backend/app/api/routes_ops.py`, `backend/app/runtimes/native_react.py` | `tests/test_spec_conformance.py` + اختبارات الواجهة | Complete |
| 9 | عقد OpenAPI الملتزم | `backend/openapi.json`, `docs/openapi.json`, `scripts/export_openapi.py` | `tests/test_openapi.py` — يُلزم تطابق الملف مع التطبيق الحيّ (49 مسارًا) | Complete |
| 10 | الواجهة الأمامية (8 شاشات) | `frontend/src/App.tsx`, `frontend/src/pages/`, `frontend/src/api/client.ts` | `npx vitest run` → **141 passed / 14 ملفًا**؛ `npx tsc --noEmit` → 0؛ `npm run build` | Partial — بعض التفاعلات تحتاج مزوّدًا حيًّا |
| 11 | ثلاث لغات + RTL/LTR + axe/WCAG | `frontend/src/i18n/`, `frontend/src/styles.css`, `tests/a11y/` | مهمة CI `a11y`؛ `node tests/ci/check-a11y-snapshots.mjs` (**29**)؛ `node tests/ci/check-i18n-gate.mjs` (**37**)؛ لقطات `docs/screenshots/a11y/` (7 `ar` + 7 `en` + 2 `fa`) | Partial — لا مقارنة بكسل |
| 12 | جسر المتصفح المحلي (loopback فقط) | `integrations/browser_bridge/` | `tests/test_browser_bridge_app.py`؛ المشغّل المستقل `integrations/browser_bridge/src/app.py` مع `GET /health` | Partial — لا وحدة systemd؛ **الرحلة 11 حمراء** |
| 13 | المستخدم النصي (userscript) | `integrations/userscript/src/`, `integrations/userscript/adapters/` | `npm run test:userscript` → **155 passed / 9 ملفات**؛ `tests/test_userscript_bundle.py` | Partial — لم يُثبت داخل Tampermonkey |
| 14 | مزوّد وهمي لاختبار المتصفح | `integrations/mock-provider/` | يُستخدم في اختبارات userscript (jsdom) | Complete — كنطاق اختبار |
| 15 | محرك التنسيق: DAG + جدولة بلا تعارض | `backend/app/orchestrator/{dag,scheduler,qa}.py`, `orchestrator/{engine,manifest,scheduler,state}.py` | `tests/orchestrator/` + `apps/backend/tests/` من داخل `bash scripts/check.sh`؛ مهمة `run_qa_checks` في CI | Partial — لا worktree/PR |
| 16 | شريحة workflows (محرك سير العمل) | `apps/backend/app/workflows/` (13 وحدة), `docs/WORKFLOWS.md` | `apps/backend/tests/` (150 اختبارًا) | Partial — لا Studio ولا `packages/contracts` |
| 17 | كومة الحاويات المحلية | `docker-compose.yml`, `infrastructure/docker/backend.Dockerfile`, `infrastructure/docker/frontend.Dockerfile`, `infrastructure/docker/backend-entrypoint.sh` | مهمة CI `containers` (`docker compose config` + إقلاع + فحص صحة) + `tests/acceptance/test_container_config.py` | Complete — محليًا فقط |
| 18 | بوابة الجودة `scripts/check.sh` | `scripts/check.sh`, `pyproject.toml` | `bash scripts/check.sh` → **`CHECK PASSED`**: ruff + format + mypy strict على 76 ملفًا + pytest **789 passed / 11 skipped / 4 xfailed** | Complete |
| 19 | خط CI بسبع وظائف | `.github/workflows/ci.yml` | `node tests/ci/check-ci-workflow.mjs` (**50**)؛ الوظائف: `validate`, `typecheck`, `check`, `run_qa_checks`, `e2e`, `a11y`, `containers` | Complete — لكن `e2e` حمراء حاليًا (§7.2) |
| 20 | بوابات الوثائق الثلاث | `tests/ci/check-delivery-docs.mjs`, `tests/ci/check-required-docs.mjs`, `tests/ci/check-progress-report.mjs` | **54 / 53 / 113** فحصًا، صفر إخفاق — نُفِّذت في هذه الجلسة | Complete |
| 21 | الأدلة الأمنية | `docs/security/REVIEW.md`, `docs/security/SECURITY.md` | `node tests/ci/check-required-docs.mjs` يشترط تهديدًا/loopback/CAPTCHA | Complete — مراجعة مكتبية، ليست pentest |

**أمانة الأرقام:** مجموع التغطية الآلية المُنفَّذة فعليًا في هذه الجلسة = **789** (بايثون) + **141** (Vitest) + **155** (userscript) + **54 + 53 + 113** (بوابات الوثائق) + **50** (مدقق CI) + **29** (لقطات a11y) + **37** (i18n) = **1,421** فحصًا. ولا رقم منها منقول من جلسة سابقة؛ الأرقام في §7 هي مخرجات الأوامر نفسها.

---

## 3. غير المُسلَّم (Explicitly not delivered)

### 3.1 شرائح غير منفَّذة (بناؤها لم يبدأ)

| القطعة | المسار المستهدف | الحالة | العائق |
|---|---|---|---|
| غلاف سطح المكتب (Electron) | `apps/desktop/` (غير موجود) | Not started | لا `electron` في `package.json`؛ لذلك أمر تشغيل سطح المكتب المطلوب في DoD المرحلة P2 (سكربت باسم `desktop`) **غير موجود** |
| الذاكرة/المعرفة/MCP/الجدولة (طور P6) | `backend/app/{memory,knowledge,mcp,schedules}/` (غير موجودة) | Not started | `knowledge_search` يعيد `not configured` عمدًا |
| Studio/المحرر البصري لسير العمل | `packages/contracts/` (غير موجود) | Not started | محرك `apps/backend/app/workflows/` مُسلَّم، أما المحرر البصري فلا |
| النشر الإنتاجي الموثوق | `docs/DEPLOYMENT.md` §5 (إجراء موثَّق) | Not started | لا TLS داخل الشجرة، لا registry/توقيع، لا نسخ احتياطي مُجرَّب |

### 3.2 ما وُصف سابقًا بأنه «الحاويات» وصار **مُسلَّمًا**

اللقطات السابقة كانت تعلن «تكوين الحاويات الحالي = لا شيء» وتُدرج ثلاث مهام معلّقة (`AATM-ed0b0d16`، `AATM-d899439f`، `AATM-dbde89d3`). **هذا لم يعد صحيحًا:** PR #29 (`AATM-cd55e4a7`) وPR #46 (`AATM-d6454199`) سلّما `docker-compose.yml` و`infrastructure/docker/backend.Dockerfile` و`infrastructure/docker/frontend.Dockerfile` و`infrastructure/docker/backend-entrypoint.sh` و`.dockerignore` و`.env.example`، ومهمة `containers` في CI تبني الكومة وتقلعها وتتحقق من صحة الخدمات الثلاث (`db`/`backend`/`frontend`). **الحد الصادق:** هذا تشغيل محلي محاكى — ليس نشرًا إنتاجيًا (§3.1).

### 3.3 ما هو مذكور كهدف في المواصفة ولم يُسلَّم

`docs/SPEC.md §10` يصف `infrastructure/docker` وملف compose — كلاهما موجود الآن. أما ما يبقى هدفًا غير مُسلَّم: `apps/desktop/` `[pending]`، و`packages/contracts/` `[pending]`، وأي مسار ذاكرة/معرفة/MCP `[pending]`.

---

## 4. خطة النشر (Deployment plan)

### 4.1 مبدأ النشر المطبَّق الآن

1. **وحدتا نشر محليتان:** (أ) العملية المباشرة — uvicorn للخلفية + خادم Vite للواجهة (وهو ما يفعله CI في مهمة `e2e`)؛ (ب) كومة الحاويات — `docker compose up -d --build` مع PostgreSQL 16 وفحص صحة لكل خدمة.
2. **لا نشر بدون بوابة خضراء** على نفس commit الرأس: `validate` + `typecheck` + `check`. **في وضع اليوم لا تُدمج شريحة جديدة ما دام `e2e` أحمر** (§7.2) إلا بإصلاحه.
3. **الأسرار خارج Git دائمًا:** `env:VAR_NAME` فقط؛ قيم CI مؤقتة صالحة للـrunner فقط؛ `.env.example` بلا قيم.
4. **الجسر على `127.0.0.1` حصرًا:** نشر حاوية جسر مكشوفة يخالف `docs/SPEC.md §3.2` ويرفضه `integrations/browser_bridge/protocol.py`. لذلك لا خدمة جسر في `docker-compose.yml`.
5. **الدمج بيد المدير** عند اخضرار CI؛ لا force-push ولا تعطيل حماية (`AGENTS.md` §3).

### 4.2 الخطوات المتسلسلة (محليًا، مُتحقَّقة)

| # | الخطوة | الأمر | معيار النجاح | تُنفَّذ اليوم؟ |
|---|---|---|---|---|
| 0 | بيئة | `npm ci` ثم `python3 -m venv .venv` و`.venv/bin/pip install -e ".[test]"` | exit 0 | ✅ |
| 1 | الأنواع | `npm run typecheck` | صامت | ✅ |
| 2 | بوابة الجودة | `bash scripts/check.sh` | `CHECK PASSED` | ✅ |
| 3 | اختبارات الواجهة | `npm test` | 141 نجحت | ✅ |
| 4 | حزمة userscript | `npm run build:userscript` ثم `npm run test:userscript` | 155 نجحت | ✅ |
| 5 | بوابات الوثائق | `node tests/ci/check-delivery-docs.mjs` · `check-required-docs.mjs` · `check-progress-report.mjs` | خضراء ثلاثتها | ✅ |
| 6 | بناء أثر الإنتاج | `npm run build` | `frontend/dist` مبنيّ | ✅ |
| 7 | الترحيلات | `cd backend && alembic upgrade head` | exit 0 | ✅ |
| 8 | تشغيل الخلفية | `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` | `curl /api/health` = 200 | ✅ (كما في CI) |
| 9 | الكومة الحاوية | `docker compose config --quiet` ثم `docker compose up -d --build` | ثلاث خدمات `healthy` + `/api/health` = 200 | ⚠️ **في CI فقط** — لا Docker في بيئة هذه الجلسة |
| 10 | رحلات E2E | `npx playwright test` | 88 نجحت | ⛔ **حمراء**: 86/88 (§7.2) |
| 11 | النشر الإنتاجي | TLS + مدير أسرار + نسخ احتياطي — `docs/DEPLOYMENT.md` §5 | بوابة §6 من `docs/DEPLOYMENT.md` | ⛔ غير منفَّذ |

### 4.3 التراجع (Rollback)

- **الصور:** وسم كل صورة بـSHA الرأس؛ التراجع = إعادة الإقلاع بالوسم السابق.
- **المخطط (SQLite):** `alembic downgrade -1` (دورة كاملة مُختبَرة في `tests/test_deployment_upgrade_rollback.py`).
- **المخطط (PostgreSQL):** `downgrade -1` **غير مُنفَّذ ولا مُختبَر** على PostgreSQL؛ ترحيل واحد فقط في الشجرة، والبوابة تحتاج مرحلَين.
- **قاعدة البيانات:** `docker compose down -v` = **محو للبيانات**؛ لا يُنفَّذ دون موافقة المشغّل.

---

## 5. المتطلبات التشغيلية (Operational requirements)

| الفئة | المتطلب | المرجع المُثبَت |
|---|---|---|
| زمن التشغيل | Python ≥3.11 (CI: 3.12) · Node 22 · npm | `requires-python` في `pyproject.toml`، و`setup-node@v4: "22"` في CI |
| المنافذ | `:3000` للواجهة · `:8000` للخلفية · `API_BASE_URL` يقود الوكيل | `vite.config.ts`, `playwright.config.ts`, `.github/workflows/ci.yml` |
| الشبكات | لا `localhost`/`127.0.0.1` في مصدر الواجهة؛ مسارات نسبية `/api` و`/ws` فقط | `AGENTS.md` §6 + `frontend/src/__tests__/no-direct-api-calls.test.ts` |
| البيانات | ملف SQLite بمسار مُطلق؛ المخطط من `alembic upgrade head`؛ في الحاويات حجم مُسمًّى `postgres-data` | `docker-compose.yml` + متغيّر CI `NEXUS_DATABASE_URL` |
| الحاويات | صور بلا root، منافذ على `127.0.0.1`، `no-new-privileges`، فحوص صحة، ولا سرّ في ملف الحاويات | `docker-compose.yml` + `tests/acceptance/test_container_config.py` |
| الأسرار | `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` — لا تُلتزمان أبدًا؛ القيم في CI مؤقتة | تعليق CI نفسه: «throwaway runner values, not real credentials» |
| Jلسة الإنتاج | cookie الجلسة يضبط `HttpOnly` و`SameSite=Lax` لكن **لا `Secure`** ⇒ يلزم تعديل قبل HTTPS إنتاجي | `docs/DEPLOYMENT.md §4` |
| الجودة | `scripts/check.sh` (style+types+tests) + `npm run typecheck` + `npm test` + بوابات `tests/ci/**` | `docs/SPEC.md §9` |
| المراقبة | لا مجمِّع سجلات ولا مراقبة خدمة ذاتية؛ المتاح `GET /health` و`GET /diagnostics/logs` على الجسر، و`docker compose logs`/`ps` | `docs/SPEC.md §13.3` (هدف) مقابل الواقع |
| قطع الخدمة | إيقاف الطوارئ داخل التطبيق مُسلَّم (DB-backed)؛ لا kill switch على مستوى العملية/الخدمة | `backend/app/api/routes_ops.py` |
| اتّساق الوثائق | أي تغيير في حالة شريحة يستلزم تحديث `docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md` في نفس الـPR وإلا فشلت البوابة | `tests/ci/check-progress-report.mjs` |

---

## 6. التوافق مع تكوين الحاويات (Compliance statement)

| الشرط | الحالة |
|---|---|
| الوثائق لا تنسب إلى المستودع ملف حاويات غير موجود | ✅ — `docker-compose.yml` و`infrastructure/docker/*` موجودة وملتزمة، والوثائق تشير إليها بالمسارات الحقيقية، و`tests/ci/check-delivery-docs.mjs` يفحص كل مسار مذكور |
| خطوات التشغيل لا تعتمد على Docker | ✅ — §4.2 البنود 0–8 تعمل بلا Docker، والمهمة `containers` منفصلة |
| القيود الأمنية للحاويات مُعلنة ومُطبَّقة | ✅ — منافذ على `127.0.0.1`، بلا حاوية جسر، بلا root، بلا سرّ في الملفات؛ كلها مفروضة بـ`tests/acceptance/test_container_config.py` |
| خطة النشر لا تخلط بين «حاويات محلية» و«نشر إنتاجي» | ✅ — §4.2 البند 9 محلي فقط، والبند 11 إنتاجي وغير منفَّذ؛ الفاصل هو §6 من `docs/DEPLOYMENT.md` |
| فحص آلي يمنع الادّعاء في الاتجاهين | ✅ — «Container-configuration consistency» في `tests/ci/check-delivery-docs.mjs` + `tests/acceptance/test_container_config.py` |
| لا تناقض مع `docs/SPEC.md` | ✅ — الطور 5 (sandbox بعزل حدود CPU/ذاكرة/شبكة) يبقى **Blocked** ولا يُزيَّف؛ الكومة الحاوية محلية ليست عزلًا |

---

## 7. الفحص النهائي (Final verification — what was actually run)

**البيئة:** Linux x86_64 · Python 3.11.2 (`.venv`) · Node v22.22.3 · npm 10.9.8 · **لا Docker ولا متصفح Playwright** في الساندبوكس (تنزيل Chromium يفشل).

### 7.1 الأوامر ونتائجها الحقيقية

```bash
bash scripts/check.sh                                             # ruff + format + mypy + pytest
npx tsc --noEmit                                                  # أنواع TS
npx vitest run                                                    # اختبارات الواجهة
npm run build                                                     # أثر الإنتاج
npm run test:userscript                                           # حزمة المستخدم النصي
node tests/ci/check-delivery-docs.mjs
node tests/ci/check-required-docs.mjs
node tests/ci/check-progress-report.mjs
node tests/ci/check-ci-workflow.mjs
node tests/ci/check-a11y-snapshots.mjs
node tests/ci/check-i18n-gate.mjs
```

| الفحص | النتيجة الفعلية |
|---|---|
| `bash scripts/check.sh` | ✅ **`CHECK PASSED`** — ruff `All checks passed!`، `127 files already formatted`، mypy `no issues found in 76 source files`، pytest **789 passed, 11 skipped, 4 xfailed** في 77.82s |
| `npx tsc --noEmit` | ✅ exit 0 بلا مخرجات |
| `npx vitest run` | ✅ **141 passed / 14 ملفًا** |
| `npm run build` | ✅ JS 220.95 kB (gzip 69.80) · CSS 5.14 kB |
| `npm run test:userscript` | ✅ **155 passed / 9 ملفات** |
| `node tests/ci/check-delivery-docs.mjs` | ✅ **54 passed, 0 failed** |
| `node tests/ci/check-required-docs.mjs` | ✅ **53 passed, 0 failed** |
| `node tests/ci/check-progress-report.mjs` | ✅ **113 passed, 0 failed** |
| `node tests/ci/check-ci-workflow.mjs` | ✅ **50 passed, 0 failed** |
| `node tests/ci/check-a11y-snapshots.mjs` | ✅ **29 passed, 0 failed** |
| `node tests/ci/check-i18n-gate.mjs` | ✅ **37 passed, 0 failed** |
| `npx playwright test --list` | ✅ **88 tests in 8 files** (44 × `chromium`/`mobile-chrome`) |
| `npx playwright test` | ⛔ **لم يُنفَّذ محليًا** — تنزيل Chromium يفشل في الساندبوكس؛ الدليل من CI فقط |
| `docker compose config` | ⛔ **لم يُنفَّذ محليًا** — لا Docker؛ الدليل من مهمة `containers` |
| `python scripts/export_openapi.py` | ✅ `wrote …/backend/openapi.json (49 paths)` — أصلح دريفت العقد (§7.2) |

### 7.2 حالتان حمراوان في CI على رأس القياس

`gh run view 46590711183 --json jobs` على push إلى `main` عند `bc299a4`: **5 خضراء** (`TypeScript checks`، `Validate CI workflow`، `Containers`، `Accessibility + RTL/LTR screenshots`، `QA checks`) و**2 حمراوان**.

**(أ) `Check script (quality gate)` — أُصلحت في هذا الفرع، وكان لها سببان لا سبب واحد.**

*السبب الأول (عقد OpenAPI):* أُعيد إنتاجه محليًا: `FAILED tests/test_openapi.py::test_exported_openapi_matches_live_app` — `backend/openapi.json` الملتزم كان أقدم من الكود (ينقصه `description` على مسارين، و`operationId` قديم `send_message_…` بدل `send_chat_message_…`، و`tags: [runs, conversations]` بدل `[conversations, chat]`). أُعيد التوليد بـ`scripts/export_openapi.py` ونُسخ إلى `docs/openapi.json`، فصار الاختبار يمرّ.

*السبب الثاني (تبعية ناقصة كشفها CI بعد إصلاح الأول):* بعد إصلاح العقد ظهرت المهمة حمراء بـ`ModuleNotFoundError: No module named 'psycopg'` في `apps/backend/tests/test_claims.py` — والخطأ **كان موجودًا على `bc299a4` أيضًا** لكنه مطمور تحت إخفاق العقد. الحزمة `postgres` في `pyproject.toml` كانت تحمل `asyncpg` وحده، بينما SQLAlchemy 2.1 يحل `postgresql://` إلى **`psycopg` v3** (تحقق مباشر: `create_engine("postgresql://…").dialect.import_dbapi().__name__` → `psycopg`)، و`apps/backend/migrations/env.py` يعيد كتابة الرابط إلى `postgresql+psycopg://`. أُضيف `psycopg[binary]` إلى الحزمة — وهو نفس ما يعتمده `apps/backend/pyproject.toml` أصلًا — فصار `pip install -e ".[test,postgres]"` في CI يثبّت السائقين معًا.

*لماذا لم يظهر محليًا:* بدون `NEXUS_TEST_POSTGRES_URL` يستخدم `apps/backend/tests/conftest.py` قاعدة SQLite بدل PostgreSQL، فلا يُحمَّل أي سائق. لهذا فحصت الإصلاح بمسارين: تشغيل `apps/backend/tests/test_claims.py` على مسار SQLite (20 نجحت)، وتشغيله مع `NEXUS_TEST_POSTGRES_URL` مضبوطًا لإثبات أن `ModuleNotFoundError` اختفى وأن الاستيراد وصل فعليًا إلى `psycopg.Connection`.

**(ب) `E2E (local frontend + backend)` — ما زالت حمراء. لم تُصلح.** من `annotations` الـjob: الفشل الوحيد هو الرحلة 11 في المشروعين:

```
tests/e2e/spec_connections_journey.spec.ts:106
1) [chromium] … 2) [mobile-chrome] › Journey 11 — Connection Manager
Error: exactly one new device must be paired
```

⇒ **86 من 88** خضراء. PR #74 (`AATM-dabc8565`) مفتوح ويعالج هذا العيب؛ لم يُدمج عند كتابة هذه الوثيقة. **هذه الوثيقة لا تُصلح العيب** ولا تدّعي خضرة `e2e`.

**نتيجة CI على رأس هذا الفرع (`a5b4cc2`، run `46604703634`): 6 من 7 خضراء و`e2e` وحدها حمراء.** وُجِدت الحمراء **بنفس نص الرحلة 11 حرفيًا** وبنفس العدد `2 failed`، أي أن العيب لم يتغيّر ولم يتفاقم بفعل هذا الفرع. هذا هو الفرق العملي بين «أصلحنا ما كان بيدنا» و«أخفينا الأحمر»: مهمة `check` انتقلت من `fail` إلى `pass`، و`e2e` بقيت `fail` بعيب منتج مذكور باسم ملفه وسطره، ومعه طلب مفتوح يعالجه.

### 7.3 ما لم يُنفَّذ ومكتوب صراحةً

- **Playwright في متصفح:** ⛔ لم يُنفَّذ في هذه الجلسة — لا متصفح. الدليل من CI فقط.
- **الحاويات:** ⛔ لم تُشغَّل محليًا — لا Docker.
- **تكافؤ PostgreSQL محليًا:** ⛔ **9 تخطيات** مسجَّلة بأسبابها (8× `NEXUS_TEST_POSTGRES_URL is not set`، 1× `the asyncpg driver is missing`).
- **`1` تخطٍّ سلوكي:** `tests/test_spec_conformance.py:1040` — فحص الصلاحية الحيّ يتخطّى لأن متغيّر عنوان الخلفية الحيّة غير مضبوط ولا خلفية تعمل في الساندبوكس (سبب التخطي مسجَّل بنصه في `docs/PROGRESS_REPORT.md §8.1`).
- **4 `xfailed`:** حالات معروفة مسبقًا ومُعلنة كـ`xfail` صريح؛ لا تُحتسب نجاحًا ولا إخفاقًا.

### 7.4 ثلاث وقائع إدارية تُسجَّل للشفافية

1. **انقطاع فحص التمهيد (للمرة الثالثة):** فحص AATM المُلزَم توقّع رأس `main` = **`e90f2efa…`**، والرأس الفعلي بعد `git fetch origin main` و`git checkout -B main origin/main` و`git pull --ff-only origin main` هو **`bc299a42…`**، والـSHA المتوقَّع **غير موجود** (`git cat-file -t` → `could not get object info`). سُجِّل الانقطاع ولم يُصنَع الأساس. على AATM تصحيح القيمة أو دفع الـcommit المطلوب.
2. **سجل المهام متأخر بشدة:** `docs/ORCHESTRATION.md` §5.1 يحمل 18 سجلًا منها 1 `done`، بينما GitHub يظهر **45 طلبًا مدمجًا** ⇒ التغطية 3 من 45 ≈ 7%. هذا الملف مملوك لعقد سجل المهام ولا يُعدَّل من مهمة توثيق التسليم؛ مسجَّل كبند عمل في `docs/PROGRESS_REPORT.md §10`.
3. **تكرار الطلب:** PR #72 المفتوح يحمل وصف هذه المهمة نفسها ويعدّل نفس الملفات. يجب اختيار نسخة واحدة عند الدمج، لا دمج الاثنتين (ستتعارضان نصًّا).

---

## 8. المخاطر والقيود (Risks & limitations)

| # | المخاطرة | الأثر | التخفيف |
|---|---|---|---|
| 1 | `e2e` أحمر على رأس القياس | لا ثقة كاملة في الرحلات | مسجَّل صراحةً في §1 و§7.2؛ PR #74 مفتوح؛ لا يُرقّى صف الرحلات إلى `Complete` |
| 1b | تبعية PostgreSQL كانت ناقصة في CI (`psycopg`) وظهرت حمراء مرتين | بوابة `check` حمراء بدون سبب منتجي | أُضيفت إلى الحزمة `postgres`؛ والدرس: إخفاق واحد يطمر التالي، فتُصلح الأسباب بالتتابع لا الأول فقط |
| 2 | لا نشر إنتاجي (TLS/registry/backup) | لا يصلح لشبكة عامة | §3.1 + `docs/DEPLOYMENT.md §6` بوابة قبل النشر |
| 3 | سجل المهام متأخر (3/45) | نسب «المهام المنجزة» مضلِّلة | `docs/PROGRESS_REPORT.md §3.2` يوثّق الفجوة ولا يستخدم الأرقام مقياس إنجاز |
| 4 | تكرار PR #72 على نفس الملفات | تعارض دمج عند التقييس | §7.4 بند 3؛ اختيار نسخة واحدة |
| 5 | بوابة التقرير كانت مجمَّدة على لقطة | كل قياس صادق يُفشل CI | أُزيلت التسعات المثبَّتة (8/15 PR، `ci_jobs_green=4`، SHA و28% ثابتة) واستُبدلت بفحوص قابلة للتحقق offline — وجُرِّبت على أربع حالات انحراف فأنتجت إخفاقات صحيحة (§9) |
| 6 | بيئة الجلسة بلا Docker/متصفح | لا دليل محلي للـE2E/الحاويات | مُعلَّق ⛔ ولم يُحوَّل إلى ادعاء |
| 7 | cookie الجلسة بلا `Secure` | جلسة غير آمنة خلف HTTPS | `docs/DEPLOYMENT.md §4` يشترطه قبل الإنتاج |
| 8 | اختلاف SHA التمهيد (§7.4 بند 1) | أساس مراجَع غير متوقَّع | موثَّق؛ على AATM التصحيح |

---

## 9. قائمة تحقّق القبول (Acceptance checklist)

| معيار القبول | الحالة | الدليل |
|---|---|---|
| `docs/DELIVERY.md` محدَّثة بالكامل لتعكس الوضع الحالي ونتائج الفحوص الفعلية | ✅ | §2 (21 قطعة بدليل) و§7 (14 أمرًا بنتائجه الحقيقية) |
| `docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md` محدَّثتان بأرقام CI والحالة دون تناقض | ✅ | كلاهما يشير إلى `bc299a42…`؛ أرقام `PROGRESS_REPORT` §11 مُعاد حسابها آليًا من جداول `IMPLEMENTATION_STATUS` بالبوابة (**113 فحصًا**) |
| لا تفاصيل قديمة أو مضلِّلة باقية | ✅ | أُعيد بناء `DELIVERY.md` كاملًا (كان يدّعي غياب `backend/` و15 وثيقة `\`pending\``)؛ صُحّح §3 و§4.2 و§5.1 و§6 من `PROGRESS_REPORT.md`، و§3 من `IMPLEMENTATION_STATUS.md` |
| التغيير مسجَّل في `docs/DEVELOPMENT_LOG.md` | ✅ | جلسة `2026-12-01 — AATM-069b35f2` بأقسام: البيئة/العمل/الاختبارات/المشكلات/الخطوة التالية |
| تمرّ بوابات الوثائق الثلاث | ✅ | **54 / 53 / 113** فحصًا، صفر إخفاق |
| تمرّ بوابة `scripts/check.sh` | ✅ | `CHECK PASSED` — 789 passed / 11 skipped / 4 xfailed |
| الاختبارات القائمة تمرّ والسلوك الجديد مُغطّى | ✅ | البوابة نفسها تعمل كاختبار للسلوك الجديد: أُثبت فشلها على 4 حالات انحراف (صف حالة مقلوب، نسبة مفبركة، SHA مفبرك، عدد وظائف CI خاطئ) ثم عودتها خضراء — §9.1 |
| عنوان الـPR يبدأ بالمُعرِّف ويستهدف `main` | ✅ | `[AATM-069b35f2-4086-49aa-89ed-aa86cacfa76e] …` → `main` |
| عدم دمج الـPR يدويًا | ✅ | لم يدمّج العامل الطلب؛ الدمج للمدير عند اخضرار CI |

### 9.1 إثبات أن البوابة تفشل فعلًا (لا مجرد أنها تمرّ)

بوابة لا تفشل على الانحراف لا تحمي شيئًا. نُفِّذت أربع حقنات انحراف مؤقتة ثم أُعيدت الحالة:

| الحقنة | النتيجة |
|---|---|
| قلب صف `Complete` → `Partial` في جدول الحالة | ❌ **6 إخفاقات** (النقاط والنسب والمتبقي كلها انحرفت) |
| تزوير `slices_weighted_pct=95` | ❌ إخفاقان (البوابة تعيد الحساب من الجدول فلا تقبل رقمًا بلا سند) |
| تزوير `measurement_head` بـSHA أصفار | ❌ إخفاق واحد (SHA يجب أن يظهر في النص خارج كتلة `facts`) |
| ادّعاء `ci_jobs_green=4` بينما `ci.yml` يعلن 7 | ❌ إخفاق واحد (يُقارَن بعدد وظائف الـworkflow الفعلي) |
| بعد استرجاع الحالة | ✅ **113 passed, 0 failed** |

---

## 10. الخلاصة

التسليم هو **تحديث وثائقي كامل ومُتحقَّق آليًا** فوق نواة قائمة فعلًا: 21 قطعة مُسلَّمة بدليل قابل للتكرار، وثلاث بوابات وثائق خضراء، وبوابة جودة كاملة خضراء، و`1,421` فحصًا آليًا نُفِّذت في هذه الجلسة. وأهم ما فيه أنه **لا يُخفي الأحمر**: وظيفتان في CI كانتا حمراوين، إحداهما أُصلحت باقتلاع سببها الفعلي (عقد OpenAPI متقادم)، والأخرى (`e2e`، الرحلة 11) موثَّقة كعيب قائم مع طلب مفتوح يعالجه. النسبة المعتمدة 76% للشرائح و38% للمراحل — والفارق بينهما هو المسافة الحقيقية إلى منتج مكتمل.
