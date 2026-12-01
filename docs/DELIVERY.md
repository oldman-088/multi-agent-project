# وثيقة التسليم — NEXUS AGENT OS (AATM-24930b64-b032-4d0c-aefe-0bc279492d99)

> **رأس التسليم المُراجَع في هذا التحديث:** `bc299a42db4240c4a43e2cc0f31e663dc51713dc` — بتاريخ 2026-12-01.
> حدّث هذه الوثيقة: AATM-e735a625-6f41-4c50-92bc-5ab04ff20d4b (إعادة قياس بعد دمج PR #70 ومزامنة `main` مع `c02d690`←`5127fcb`).
> المرجعية الحاكمة: `docs/SPEC.md`؛ عقد المهام الوحيد: `docs/ORCHESTRATION.md`. الأرقام المُعاد حسابها لكل مقاطع الحالة تُوثَّق في `docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md`، وسجل الجلسات في `docs/DEVELOPMENT_LOG.md`.

## 1. القطع المنجزة — Delivered pieces

كل سطر أدناه مُقاس على الرأس المُعلن أعلاه، لا على ذاكرة جلسة سابقة:

| القطعة | الحالة | الدليل الآلي |
|---|---|---|
| خلفية FastAPI موحّدة (`backend/`) مع عقد OpenAPI مُصدَّر يُفرض مزامنته | Complete | `tests/test_openapi.py` (49 مسارًا في `backend/openapi.json` و`docs/openapi.json` بعد إعادة التصدير في هذا التحديث) |
| مصادقة JWT + RBAC + عزل المستأجرين | Complete | `tests/acceptance/test_full_flow.py`، `tests/acceptance/test_resource_access.py`، `tests/test_spec_conformance.py` |
| محرك التنسيق: DAG، مطالبات ذرّية، إعادة تخطيط، جدولة | Partial | `tests/orchestrator/` + `apps/backend/tests/` (حلقة git/PR للفرق غير موجودة — انظر `docs/IMPLEMENTATION_STATUS.md` §1) |
| شريحة محرك سير العمل (`apps/backend/app/workflows/`) وتوثيقها | Partial | `docs/WORKFLOWS.md` + 151 اختبارًا في `apps/backend/tests`؛ المحرّر البصري لم يُسلَّم |
| جسر المتصفح المحلي + userscript معياري | Partial | `tests/test_browser_bridge_app.py`، حزمة `integrations/userscript/dist/nexus.user.js` تُبنى وتُختبر في البوابة |
| واجهة Web كاملة RTL/عربي/إنجليزي/فارسي + لقطات a11y | Complete | `npm test` (141 اختبارًا في 14 ملفًا)، `tests/a11y/` و29 فحصًا في `tests/ci/check-a11y-snapshots.mjs` |
| توافق PostgreSQL: ترحيلات، تراجع، ترقية على قاعدة مستعادة | Complete | `tests/test_postgres_parity.py` يجري في وظيفة `check` CI فوق خدمة `postgres:16` |
| تكوين حاويات: `docker-compose.yml` + صور backend/frontend + فحص صحة | Complete | `tests/acceptance/test_container_config.py` + وظيفة `containers` CI (بناء +3 حاويات سليمة + `/api/health`) |
| سطر CI كامل: `validate` / `typecheck` / `check` / `run_qa_checks` / `containers` / `a11y` / `e2e` | Complete | `tests/ci/check-ci-workflow.mjs` (50 فحصًا) |
| عقد الاختبار الأسود + عقود الرحلات | Complete | `tests/test_spec_compliance.py`، `tests/test_e2e_journey_contract.py` |
| سجل تحقق نشر على PostgreSQL (نسخ احتياطي/استعادة/TLS) | Complete | `scripts/check-production-smoke.sh` + `tests/acceptance/test_production_smoke_contract.py` (نتيجة PR #70 أدناه) |
| نشر production فعلي: TLS موثوق، secret manager، استضافة خارجية | **Not started** | لا شيء في الشجرة يضيف نشرًا خارج CI؛ التفاصيل في `docs/IMPLEMENTATION_STATUS.md` §1 |
| حلقة فريق برمجي: worktree ← draft PR ← مراجعة ← دمج بشرية | **Not started** | `orchestrator/` بلا أي تكامل git؛ المحرّك فقط مُسلَّم |
| Desktop/Electron، وMCP، وجداول/معرفة (schedules/knowledge) | **Not started** | لا حزمة electron ولا وحدات schedules/knowledge في الشجرة |

التفصيل الكامل (24 صفّا في §1 و9 صفوف في §2) مع أوزان النسبة يُعاد حسابه آليًا من `docs/IMPLEMENTATION_STATUS.md` عبر `node tests/ci/check-progress-report.mjs`.

## 2. خطة النشر — Deployment plan

المسار المباشر هو مسار التسليم الأساسي، ومسار الحاويات مكافئ له ومُختبَر في CI:

1. **مباشر (تطوير/تسليم):** `npm ci` ثم `npm run dev` للواجهة (منفذ 3000، والوسيط يمرّر `/api` إلى `127.0.0.1:8000`)، وتشغيل الخلفية عبر `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000` بعد `alembic upgrade head`. فحص الصحة: `curl http://127.0.0.1:8000/api/health`.
2. **حاويات:** `docker compose up --build` من جذر المستودع — يبني صور `backend` و`frontend` ويُشغّل PostgreSQL خلف Nginx. وظيفة `containers` في `.github/workflows/ci.yml` تنفّذ `docker compose config` ثم البناء ثم الانتظار حتى تصبح الحاويات الثلاث سليمة ثم تفحص `/api/health` عبر الـ proxy؛ هذا ما يثبت أن المسار يعمل، لا ادعاء هذه الوثيقة.
3. **نشر production:** **لم يُنفَّذ.** PR #70 (دمج `50f6c4c5`، 2026-11-30) سجّل تحققًا داخل CI لا نشرًا: تشغيل `scripts/check-production-smoke.sh` في وظيفة `containers` على run `46522176746` (job `142213705128`) نفّذ جولة `pg_dump -Fc`/`pg_restore` في قاعدة معزولة مع بقاء صف مُزرع حيًّا، ثم Nginx بشهادة ذاتية موقّعة أنجز تهيئة TLS وفحص `/api/health` عبر HTTPS من الواجهة والخلفية وPostgreSQL (`database: ok`)، مع ترقية alembic على قاعدة مستعادة (`0001_initial_schema` وحدها). القيود المُصرَّح بها في PR نفسه: لا مجموعة بيانات إنتاج حقيقية، ولا شهادة TLS موثوقة علنًا، ولا ترقية من إصدار مُأهّل سابق (لا ترحيل سلف). ما يزال مطلوبًا قبل أي نشر فعلي: شهادة موثوقة، secret manager خارج المستودع، واستضافة — وكلها مسجّلة `Not started` في `docs/IMPLEMENTATION_STATUS.md`.

## 3. المتطلبات التشغيلية — Operational requirements

- **المنافذ:** الواجهة `3000` (تطوير) أو `4173` (`npm run preview`)؛ الخلفية `8000`؛ قاعدة PostgreSQL داخل compose على `5432` غير مكشوفة للعميل؛ جسر المتصفح يربط على loopback فقط (`127.0.0.1`) — ربطه بأي واجهة أخرى ممنوع.
- **متغيّرات `NEXUS_*` التي تضبطها خطوط CI (كلها موثَّقة هنا وفي `docs/RUNBOOK.md`، ولا تُخترع وثيقة متغيّرًا لا تعرفه):**

| المتغيّر | الغرض |
|---|---|
| `NEXUS_ENV` | بيئة التشغيل (`ci` في خطوط CI) |
| `NEXUS_DATABASE_URL` | نص اتصال قاعدة البيانات (PostgreSQL في CI، SQLite افتراضيًا محليًا) |
| `NEXUS_TEST_POSTGRES_URL` | PostgreSQL اختباري لاختبارات التوافق و`apps/backend/tests` |
| `NEXUS_JWT_SECRET` | مفتاح توقيع JWT — سر، لا يُكتب في أي ملف مُتتبَّع |
| `NEXUS_ENCRYPTION_KEY` | مفتاح تشفير البيانات الحسّاسة — سر، لا يُكتب في أي ملف مُتتبَّع |
| `NEXUS_RUN_MIGRATIONS` | هل تنفَّذ ترحيلات alembic عند الإقلاع |
| `NEXUS_ALLOWED_ORIGINS` | قائمة أصول CORS المسموحة |

- **قواعد الأسرار:** لا يُرفق `.env` ولا أي قيمة حيّة للمفتاحين إلى المستودع؛ `.env.example` يحوي قوالب فارغة فقط. بوابتا `tests/ci/check-delivery-docs.mjs` و`tests/ci/check-progress-report.mjs` تفحصان الاتساق وانعدام الأسرار.
- **مدخلات التشغيل:** حزمة Node عبر `package.json` (`npm ci`، ثم `npm run dev` أو `npm run start:frontend` للواجهة)، وحزمة Python عبر `pip install -e ".[test]"` (و`.[test,postgres]` لاختبارات PostgreSQL كما في وظيفة `check` CI).

## 4. تكوين الحاويات — Container configuration compliance

- المستودع يشحن تكوين حاويات فعليًا: `docker-compose.yml` في الجذر + `Dockerfile` للخلفية و`infrastructure/docker/` (صور backend وfrontend وNginx) — لذلك أوامر `docker compose …` في هذه الوثيقة مُقدَّمة كأوامر قابلة للتشغيل لا كهدف مُعلَّق.
- مطابقة البوابة: `node tests/ci/check-delivery-docs.mjs` يقارن كل أمر حاوية في الوثيقتين بما هو موجود فعلًا في المستودع (`containerGroundTruth.present = true`)؛ لو اختفى التكوين لأصبح أي أمر بلا علامة صراحة فشلًا.
- ما تُثبته الحاويات اليوم: بناء الصور، وصحّة ثلاث حاويات (backend، frontend، postgres) و`/api/health` عبر proxy في كل تشغيل CI. ما لا تثبته: نشر production، وTLS موثوق، وإدارة أسرار خارجية (انظر §2).
- الاختبار الآلي المطابق: `tests/acceptance/test_container_config.py` (36 اختبارًا) يفحص compose والصور و`HEALTHCHECK` وentrypoint والترحيلات قبل الإقلاع.

## 5. الفحص النهائي — Final verification (2026-12-01, base `bc299a42`)

أوامر شُغِّت فعليًا في هذه الجلسة، ونتائجها الحقيقية (لا تقدير):

| الأمر | النتيجة الفعلية |
|---|---|
| `bash scripts/check.sh` | نجاح: ruff check + format (127 ملفًا) + mypy strict (76 ملفًا) + بناء حزمة userscript + pytest = **791 ناجحًا، 10 متخطّيين، 4 xfail، 0 إخفاق** — والسطر الأخير `CHECK PASSED` |
| `node tests/ci/check-delivery-docs.mjs` | **54 passed, 0 failed** |
| `node tests/ci/check-required-docs.mjs` | **53 passed, 0 failed** |
| `node tests/ci/check-progress-report.mjs` | **107 passed, 0 failed** (بعد إعادة مطابقة الأرقام مع جداول `docs/IMPLEMENTATION_STATUS.md`) |
| `node tests/ci/check-ci-workflow.mjs` | **50 passed, 0 failed** |
| `node tests/ci/check-a11y-snapshots.mjs` | **29 passed, 0 failed** |
| `node scripts/check-i18n.mjs` + `node tests/ci/check-i18n-gate.mjs` | 92 مفتاحًا مكتملًا عبر ar/en/fa + **37 passed, 0 failed** |
| `npm test` (vitest) | **141 passed (14 ملفًا)** |
| `npm run typecheck` + `npm run typecheck:userscript` | نجاح (صفر أخطاء) |
| `npm run test:userscript` | **155 passed (9 ملفات)** |

ما لم يُنفَّذ في هذه البيئة ويُنفَّذ في CI:

- ⛔ **Playwright E2E لم يُنفَّذ محليًا** (بيئة التسليم بلا متصفح): الرحلات الثمانية+تعمل في وظيفة `e2e` CI على كل تغيير في الواجهة/الخلفية؛ إصلاح جذر الرحلة 11 (رمز اقتران يقرأ من `pairing-code-value`) مُطبَّق في هذا التحديث ومُختبَر ببوابة `tests/test_e2e_journey_contract.py`.
- ⛔ **`docker compose build` لم يُنفَّذ محليًا** (لا Docker في بيئة التسليم): الوظيفة `containers` في CI تنفّذه في كل تشغيل وتفحص الصحة.
- رصد CI عند هذا الرأس (run `46590711183` على `main`): 5 وظائف ناجحة ووظيفتان مُفشلتان مسبقان — `check` (نقص `psycopg` في extra + انزياح openapi) و`e2e` (الرحلة 11 ×2) — وكلاهما مُعالج في هذا التحديث (انظر §8)؛ الوظائف لا تُعتبر خضراء إلا بعد إعادتها على هذا الـ PR.

## 6. قائمة تحقّق القبول — Acceptance checklist

- [x] كل مقاطع الحالة تُعاد حسابها آليًا: `node tests/ci/check-progress-report.mjs` أخضر على جداول مُحدَّثة (107 فحصًا).
- [x] بوابة التسليم تقارن الادعاءات بالشجرة الحقيقية: `node tests/ci/check-delivery-docs.mjs` أخضر (54 فحصًا).
- [x] بوابة الوثائق المطلوبة: `node tests/ci/check-required-docs.mjs` أخضر (53 فحصًا).
- [x] بوابة الجودة الشاملة: `bash scripts/check.sh` انتهى بـ `CHECK PASSED`.
- [x] رقم المهمة مُثبت: AATM-24930b64-b032-4d0c-aefe-0bc279492d99 في عنوان هذه الوثيقة، ورأس القاعدة مُعلَن في أول سطر.
- [x] كل سكربت npm مذكور في هذه الوثيقة موجود في `package.json`، وكل متغيّر `NEXUS_*` المذكور يضبطه CI فعلًا.
- [ ] الرحلات E2E في متصفح حقيقي: تُشغَّل في وظيفة `e2e` على هذا الـ PR (لم تُشغَّل محليًا — سبب صريح في §5).
- [ ] نشر production فعلي بشهادة موثوقة وsecret manager: خارج هذا التسليم، `Not started` في `docs/IMPLEMENTATION_STATUS.md`.

## 7. حدود هذا التسليم ومسارات `[pending]`

- علامة `[pending]` تعني «مذكور لإكمال الصورة المعمارية ولم يُسلَّم في هذه الشجرة» — دليل العلامات في `docs/RUNBOOK.md`.
- لا يُدَّعى اكتمال المشروع ولا جاهزية للنشر في أي وثيقة؛ النسبة المُعاد حسابها وأوجه النقص في `docs/PROGRESS_REPORT.md` §4.
- `docs/DEPLOYMENT.md` يوضّح أن وظائف CI ليست آلية نشر؛ هذا التسليم لا يضيف آلية نشر جديدة.
- اختبارات الدمج والقبول تُجرى بالحجم الذي تسمح به البيئة؛ ما لم يُشغَّل يُسجَّل صراحةً في §5 بدل أن يُقدَّم كمغطى.

## 8. ما تغيّر في تحديث 2026-12-01 (AATM-e735a625)

- **إعادة تصدير العقد:** `python scripts/export_openapi.py` عادل `backend/openapi.json` و`docs/openapi.json` مع التطبيق الحيّ (كانت الوظيفة `check` تفشل بـ `test_exported_openapi_matches_live_app`).
- **سائق PostgreSQL:** أُضيف `psycopg[binary]>=3.1` إلى extra الجذر `[postgres]` — سبب إخفاق وظيفة `check` على `main` (`ModuleNotFoundError: No module named 'psycopg'` في `apps/backend/tests/conftest.py`)، مع اختبار حارس جديد في `tests/acceptance/test_container_config.py`.
- **جذر إخفاق الرحلة 11:** أُضيف `data-testid="pairing-code-value"` إلى عرض رمز الاقتران، وتقرأه الرحلتان وواجهة الاختبار بدل نص العرض المُوسَّم بالتسمية المحلية (كان يُرسل إلى `pair/complete` فترفضه الواجهة بـ 422 ولا يقترن جهاز)؛ عقد ساكن في `tests/test_e2e_journey_contract.py` يمنع الرجوع.
- **وثائق الحالة:** أُعيدت كتابة هذه الوثيقة و`docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md` على الرأس المُعلن، وحُذفت ادّعاءات بطلة (مثل «لا compose/Dockerfile» و«mock-provider غير موجود»).
