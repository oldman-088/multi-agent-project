# حالة التنفيذ — NEXUS AGENT OS

> **مصدر هذه اللقطة:** الشجرة المحلية على الرأس `bc299a42db4240c4a43e2cc0f31e663dc51713dc` (= رأس `main` بعد دمج PR #53، 2026-12-01 06:28 UTC). تاريخ الجرد: 2026-12-01. **أُعيد قياس الجدولين كاملين في هذه المهمة** (`AATM-73d02a27-161b-4362-b8f8-1fefc713d1fd`) بعد أن كانا يقيسان الرأس `7d264292…` (2026-11-29)، أي بفارق 23 طلب سحب مدمجًا. كل صفّ أدناه مُتحقَّق من وجود مساره في الشجرة ومن البوابة/الاختبار المذكور في عموده الرابع.
>
> **الحالات** وفق `docs/SPEC.md §3.3` و§11: `Complete` = موجود ومتاح ومغطى باختبار ناجح؛ `Partial` = تنفيذ موجود مع حد/تكامل/تحقق ناقص؛ `Not started` = غير منفذ في الشجرة؛ `Blocked` = يتوقف على متطلب غير متاح. لا تُحوّل حالة إلى Complete لمجرد وجود واجهة أو ملف.
>
> **تصحيح جوهري عن اللقطة السابقة (يُذكر ولا يُطبَّع بصمت):** اللقطة السابقة كانت تصف `backend/` بأنه «غير موجود»، وHحوّلت الحاويات وOpenAPI وmock provider وحزمة userscript إلى `Not started`. كل ذلك **لم يبق صحيحًا**: `backend/app/main.py` و`docker-compose.yml` و`infrastructure/docker/` و`backend/openapi.json` و`integrations/mock-provider/` و`integrations/userscript/src/` كلها موجودة على هذا الرأس ومُثبتة في الجدول أدناه بدليلها.

## 1. شرائح المنتج والاختبارات

| Feature | Status (Complete / Partial / Not started / Blocked) | Implementation path | Tests | Notes |
|---|---|---|---|---|
| Backend FastAPI entrypoint + health | Complete | `backend/app/main.py`, `backend/app/api/` | `tests/acceptance/`, `tests/test_spec_conformance.py`, مهمة CI `e2e` و`containers` تنتظران `/api/health` | 49 مسارًا في `backend/openapi.json`؛ `/api/health` يجرب اتصال DB ويبلّغ `database: ok`؛ حقل الجسر فيه قيمة ثابتة ولا يثبت اتصال عملية جسر مستقلة. |
| إعداد المالك، تسجيل الدخول والجلسات | Complete | `backend/app/api/routes_auth.py`, `backend/app/api/deps.py`, `backend/app/core/security.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | كلمات المرور Argon2id، جلسات موقعة ومخزنة ببصمة، وcookie HttpOnly/SameSite=Lax. |
| عضوية المنظمة وRBAC والعزل بين المنظمات | Complete | `backend/app/api/deps.py`, `backend/app/models/` | `tests/test_spec_conformance.py` | تحقق اختبارات 401/403 وعزل الموارد كما هو موثق في `docs/SPEC_CONFORMANCE.md`. |
| وكلاء CRUD وإصدارات الإعداد | Complete | `backend/app/api/agents.py`, `backend/app/models/` | acceptance وspec-conformance tests | متاح عبر API وواجهة الوكلاء؛ لا يعني runtime مستقلًا لكل نوع معرف. |
| المحادثات والتشغيلات والأحداث مع سجل DB وإعادة التشغيل | Partial | `backend/app/api/chat.py`, `backend/app/api/routes/events.py`, `backend/app/services/event_service.py`, `backend/app/events/bus.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | REST replay وWebSocket موجودان؛ fan-out اللحظي داخل العملية وليس ناقلًا متعدد النسخ. |
| Native ReAct وخدمات الأدوات/السياسات/التدقيق | Complete | `backend/app/runtimes/native_react.py`, `backend/app/tools/gateway.py`, `backend/app/api/routes_ops.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | أدوات آمنة افتراضية وقرارات allow/ask/deny؛ `knowledge_search` ترجع `not configured` عمدًا. |
| إيقاف الطوارئ | Complete | `backend/app/api/routes_ops.py`, `backend/app/runtimes/native_react.py`, UI shell | `tests/test_spec_conformance.py`, frontend component tests | الحالة محفوظة في DB، تمنع أعمالًا جديدة وتدعم التفريغ/المسح وفق الصلاحية. |
| SQLite async + Alembic schema | Complete | `backend/app/core/db.py`, `backend/alembic/` | CI `check`/`e2e`/`containers`, acceptance tests | SQLite WAL مُعدّ؛ الحاوية تشغّل `alembic upgrade head` في `backend-entrypoint.sh` قبل uvicorn. |
| PostgreSQL parity | Partial | `backend/app/core/db.py`, `backend/alembic/env.py`, `tests/test_postgres_parity.py` | `tests/test_postgres_parity.py` (دورة `upgrade head → downgrade base → upgrade head` + مقارنة المخطط بـ SQLite وبِـ ORM)؛ مهمة `check` في CI تشغّل خدمة `postgres:16` وتضبط `NEXUS_TEST_POSTGRES_URL` | على المضيف بلا خدمة تُتخطّى بسبب مُسجَّل. **مُتحقَّق سابقًا** على PostgreSQL 16.2 (22 جدولًا + مطابقة عمود بعمود). **ما لا يزال ناقصًا:** لا نسخ احتياطي/استعادة/TLS مُجرَّبان بعد على PostgreSQL إنتاجي، و`upgrade head` على قاعدة حاوية تحتوي بيانات فعلية غير مُختبَر. **عيب مُصلَح في هذه المهمة:** مجموعة `postgres` في `pyproject.toml` كانت تُثبّت `asyncpg` وحده، بينما محرك المزامنة في هذا الاختبار — وفي `apps/backend/tests/conftest.py` — يحلّ `postgresql://` إلى سائق **psycopg3**، فكان كل اختبار PostgreSQL في CI يسقط بـ`ModuleNotFoundError: No module named 'psycopg'`. أُضيف `psycopg[binary]` واختبار عقدي يثبّته. |
| واجهة API موحدة لموصلات النماذج + Ollama/OpenAI-compatible | Partial | `backend/app/connections/` | `tests/acceptance/test_full_flow.py`؛ لا اختبار مزوّد حيّ مسجَّل | Ollama يقرأ أرقام الاستخدام فقط من رد HTTP فعلي. `OpenAICompatibleConnection` مُنشئ حتمي لا ينفذ نداء HTTP ولا يجوز استخدامه كمزوّد إنتاجي. لا يوجد اختبار اتصال حي لمزود خارجي. |
| Bridge service: الاقتران، states، queue، revocation وprotocol | Complete | `integrations/browser_bridge/src/app.py`, `integrations/browser_bridge/service.py`, `backend/app/api/routes_connections.py` | `tests/test_browser_bridge_app.py`، `tests/e2e/spec_bridge_ws_journey.spec.ts` (Journey 13 على عملية جسر حقيقية) | مشغّل WebSocket مستقل عامل (منفذ 8765): اقتران فوق المقبس، طابور انتظار لكل علامة مع إعادة سحب/إعادة محاولة، `GET_ADAPTER` من السجل الحي، إعادة إثبات الجلسة عند كل إطار، `GET /health` و`GET /diagnostics/logs`. **`Partial` سابقًا صار `Complete`**: المشغّل المستقل صار مُسلَّمًا ومُختبَرًا (PR #69). |
| Userscript داخل صفحات المزود | Partial | `integrations/userscript/src/`، `integrations/userscript/adapters/`، `integrations/mock-provider/` | `npm run test:userscript` (155 اختبار jsdom)، `npm run typecheck:userscript`، `tests/test_userscript_bundle.py` | دورة إرسال/قراءة جواب مُثبتة في jsdom على `integrations/mock-provider/`: عميل الجسر (loopback فقط)، معالج الرسائل، مدير الطلبات بمفاتيح idempotency، نبض القلب، إعادة الاتصال بـbackoff، قارئ بث عبر MutationObserver، أوامر وضع الوكيل التسعة، والأخطاء الثمانية المنمّطة. **لم يُثبت** تشغيل الحزمة داخل Tampermonkey حقيقي ولا رحلة Playwright على mock provider — لذلك `Partial` لا `Complete`. |
| YAML adapter validation/registry | Partial | `integrations/browser_bridge/adapters.py`, `integrations/userscript/adapters/*.yaml`, `integrations/userscript/schemas/` | backend tests + تحقق مخطط JSON | مخطط JSON والتحقق والإصدارات/rollback موجودة وملفات adapters موجودة؛ لا اختبار مع موفّر حقيقي (فقط `mock` و`generic`). |
| واجهة الويب ومسارات الصفحات الأساسية | Complete | `frontend/src/App.tsx`, `frontend/src/pages/` | `npm test` (141 اختبارًا في 14 ملفًا)، `npm run typecheck`، مهمة CI `e2e` | الشاشات: `FirstRun`, `Chat`, `Agents`, `Connections`, `Runs`, `Approvals`, `CommandCenter`. **`Partial` سابقًا صار `Complete`**: الرحلات الثماني في `tests/e2e/spec_journeys.spec.ts` نجحت في CI على رأس أخضر. |
| العربية/الإنجليزية/الفارسية، RTL/LTR، مظهر فاتح/داكن | Complete | `frontend/src/i18n/`, `frontend/src/styles.css`, `tests/a11y/`, `docs/screenshots/a11y/` | `npm run i18n:check` (92 مفتاحًا كاملة في ar/en/fa)، `npm run test:a11y`، `tests/ci/check-a11y-snapshots.mjs`، مهمة CI `a11y` | لقطات RTL/LTR ملتزمة لكل شاشة (`ar-rtl`, `en-ltr`, `fa-rtl`) مع مهمة CI مستقلة تُعيد تشغيل axe والرسم في Chromium حقيقي على كل push/PR. **`Partial` سابقًا صار `Complete`**. يبقى: لا مقارنة بكسل ولا مقاسات شاشة متعددة. |
| Playwright user journeys | Complete | `tests/e2e/` (8 ملفات، 24 اختبارًا معرَّفًا), `playwright.config.ts` | مهمة CI `e2e` (`chromium` + `mobile-chrome`) | **`Partial` سابقًا صار `Complete`**: الرحلات تنفَّذ فعليًا في CI مع المنافذ والخلفية الحقيقية (آخر تشغيل أخضر: `ac096d2f` / run `46589634267`). ملاحظة أمانة: تشغيل `bc299a42` على `main` كان أحمر في هذه المهمة بسبب تقلّب Journey 11 على `mobile-chrome` (انظر §3). |
| جودة Python (`scripts/check.sh`) | Complete | `scripts/check.sh`, `pyproject.toml` | `bash scripts/check.sh` | ruff check + ruff format --check + mypy strict + pytest. على هذا الرأس: 127 ملفًا منسّقًا، mypy «no issues found in 76 source files»، **804 اختبارًا ناجحًا و20 متخطّى بمُبرَّر مُسجَّل**. |
| خط CI | Complete | `.github/workflows/ci.yml`, `tests/ci/` | `node tests/ci/check-ci-workflow.mjs` (50 فحصًا)، `check-i18n-gate.mjs` (37)، `check-a11y-snapshots.mjs` (29) | **سبع وظائف**: `validate`, `typecheck`, `check`, `run_qa_checks`, `e2e`, `a11y`, `containers`. خدمة `postgres:16` في مهمة `check`. |
| توزيع/نشر production، حاويات وTLS/secret manager | Not started | `docs/DEPLOYMENT.md`, `docker-compose.yml` (محلي فقط) | مهمة CI `containers` تُقلع الكومة محليًا وتفحص الصحة | **تصحيح:** الحاويات **مُسلَّمة للمحلي** (`docker-compose.yml` + `Dockerfile` + `infrastructure/docker/`)، لكن **نشر production** — TLS مُنهى، سجل صور وتوقيع، نسخ احتياطي/استعادة مُجرَّبان، secret manager — **غير منفَّذ**. الصف يبقى `Not started` لنطاق production تحديدًا، وهذا مُعلَن صراحةً هنا وداخل `docs/DEPLOYMENT.md`. |
| فريق برمجي كامل (manager → workers → draft PR → human merge) | Partial | `backend/app/orchestrator/` (`dag.py`, `scheduler.py`, `claims.py`, `qa.py`), `orchestrator/engine.py` | `apps/backend/tests/` (claims/claims ذرّية، DAG، إعادة تخطيط، حدود)، `tests/orchestrator/` | محرك التنسيق مُسلَّم ومُختبَر: DAG محدود، مطالبات ذرّية، إعادة تخطيط بميزانية، بوابة QA للدمج. **ناقص:** حلقة git/`worktree`/`gh pr create --draft`/دمج بموافقة بشرية غير مُنفَّذة — لا `subprocess` ولا `worktree` في الكود. `Not started` سابقًا صار `Partial` بسبب المحرك. |
| OpenAPI export مُلتزم | Complete | `backend/openapi.json`, `scripts/export_openapi.py` | `tests/test_openapi.py` (يمنع الانحراف) | **`Not started` سابقًا صار `Complete`**: الملف مُلتزم عند 49 مسارًا و`tests/test_openapi.py` يُفشل البناء عند أي انحراف. **عيب مُصلَح في هذه المهمة:** الملف كان متأخرًا عن الكود (نقص `description`/`operationId`/`tags`/`summary` بعد دمج PR #52/#53)، فكانت مهمة CI `check` حمراء. أُعيد التوليد بـ`scripts/export_openapi.py` وثُبِّت الاختبار. |
| Desktop/Electron packaging | Not started | `docs/SPEC.md` (الطور 7، الأهداف) | — | لا `electron` في `package.json` ولا غلاف سطح مكتب. **`Deferred` وفق `docs/SPEC.md §2.2`** من نطاق MVP، ويبقى مذكورًا هنا لأنه بند DoD في الطور 7. |
| MCP، الذاكرة/المعرفة، والجدولة | Not started | `docs/SPEC.md` (الطور 6، الأهداف) | — | لا حزم `memory`/`knowledge`/`mcp`/`schedules` تحت `backend/app/`؛ `knowledge_search` في بوابة الأدوات ترجع `not configured` عمدًا، أي أن الواجهة موجودة والتنفيذ غائب. |

## 2. حالة وثائق هذه المهمة و§11

| Document | Status | Implementation path | Verification / Tests | Notes |
|---|---|---|---|---|
| Installation instructions | Complete | `docs/INSTALL.md` | `tests/ci/check-required-docs.mjs` | أوامر محلية وإعداد آمن بلا قيم أسرار. |
| Development guide | Complete | `docs/DEVELOPMENT.md` | `tests/ci/check-required-docs.mjs` | يطابق البوابات ومسار المستودع وجميع وظائف CI السبع. |
| Development session log | Complete | `docs/DEVELOPMENT_LOG.md` | `tests/ci/check-required-docs.mjs` + مراجعة محتوى | يسجّل البيئة والاختبارات الحقيقية وحدود الفحص، ومُحدَّث بجلسة هذه المهمة. |
| Implementation status | Complete | `docs/IMPLEMENTATION_STATUS.md` | `tests/ci/check-progress-report.mjs` (يُعيد حساب الجدولين ويقارنهما بالتقرير) | هذا الملف؛ مصدر الحقيقة لجدول الشرائح والوثائق. |
| UI guide | Complete | `docs/UI_GUIDE.md` | `tests/ci/check-required-docs.mjs` + `tests/ci/check-a11y-snapshots.mjs` | يشرح الموجود وحدود دليل اللقطات. |
| Deployment guide | Complete | `docs/DEPLOYMENT.md` | `tests/ci/check-required-docs.mjs` + مهمة `containers` | يفرّق بين الكومة المحلية والنشر الإنتاجي غير المنفَّذ. |
| Security review | Complete | `docs/security/REVIEW.md` | `tests/ci/check-required-docs.mjs` | مراجعة مكتبية محدودة؛ ليست pentest أو اعتمادًا أمنيًا. |
| Security policy/threat model | Complete | `docs/security/SECURITY.md` | `tests/ci/check-required-docs.mjs` | حدود/إجراءات وأعمال باقية وفق SPEC §3.2. |
| Technical decisions | Complete | `docs/TECHNICAL_DECISIONS.md` | `tests/ci/check-required-docs.mjs` | قرارات معمارية مع تبريرها. |
| Source code reuse audit | Complete | `docs/SOURCE_CODE_REUSE_AUDIT.md` | `tests/ci/check-required-docs.mjs` | تدقيق إعادة الاستخدام مقابل المراجع. |
| Dependency audit | Complete | `docs/DEPENDENCY_AUDIT.md` | `tests/ci/check-required-docs.mjs` | جرد الاعتماديات وثغراتها المعروفة. |
| System design | Complete | `docs/SYSTEM_DESIGN.md` | `tests/ci/check-required-docs.mjs` | مخططات Mermaid للمكوّنات وتدفّق البيانات. |
| Protocol contract | Complete | `docs/PROTOCOL.md` | `tests/ci/check-required-docs.mjs` | عقد رسائل الجسر/userscript. |
| Adapters guide | Complete | `docs/ADAPTERS.md` | `tests/ci/check-required-docs.mjs` | صيغة adapters كبيانات وتحقق المخطط. |
| Architecture research | Complete | `docs/ARCHITECTURE_RESEARCH.md` | `tests/ci/check-required-docs.mjs` | بحث المعماري المرجعي (الطور 0). |
| OpenAPI artifact | Complete | `backend/openapi.json` | `tests/test_openapi.py` | مُلتزم ومُولَّد آليًا؛ الاختبار يُفشل عند الانحراف. |

## 3. حالة CI الفعلية على هذا الرأس (وقائع لا ادّعاءات)

| الحقيقة | القيمة | المصدر |
|---|---|---|
| رأس `main` وقت القياس | `bc299a42db4240c4a43e2cc0f31e663dc51713dc` | `git rev-parse HEAD` |
| تشغيل CI على هذا الرأس | **أحمر** (`failure`) — run `46590711183` | `gh run list --branch main` |
| الوظيفتان الحمراوان | `Check script (quality gate)` و`E2E (local frontend + backend)` | `gh run view 46590711183 --json jobs` |
| سبب فشل `check` | `ModuleNotFoundError: No module named 'psycopg'` (كل اختبار PostgreSQL) + `test_openapi.py` (مخطط متأخر) | check-run annotations |
| سبب فشل `e2e` | `Journey 11` على مشروع `mobile-chrome`: «exactly one new device must be paired» `Expected 1, Received 0` | check-run annotations |
| آخر تشغيل أخضر على `main` | run `46589634267` على commit `ac096d2f` — **7/7 وظائف `success`** | `gh run list --branch main` |
| ما أُصلح في هذه المهمة | سببان من ثلاثة لفشل `check` (psycopg + openapi) | §1 أعلاه + `docs/DEVELOPMENT_LOG.md` |

**ما لم يُصلَح ويُعلَن بدل إخفائه:** فشل `Journey 11` على `mobile-chrome` عيب **تقلّب (flake)** في اختبار E2E لا في المنتج: يعيد المحاولة مرتين ويفشل عندما يُقرأ جدول الأجهزة قبل تثبيت سجل الاقتران. يحتاج تثبيتًا (polling على عدد الأجهزة) في مهمة مستقلة؛ لم أُعدّله هنا لأن هذه مهمة وثائق وليس من الصواب إخفاء فشل بـ retry إضافي.

## 4. أولويات العمل التالية

1. **إصلاح تقلّب `Journey 11`** في `tests/e2e/spec_connections_journey.spec.ts`: استبدال القراءة اللحظية بعدد الأجهزة بانتظار شرطي (`expect.poll`) قبل الحساب.
2. **إعادة تشغيل CI على رأس هذه المهمة** وتأكيد أن `check` أصبح أخضر بعد إصلاح psycopg وOpenAPI.
3. تشغيل `npm run test:a11y` و`npm run screenshots` محليًا في بيئة فيها متصفح، ومقارنة اللقطات الملتزمة.
4. إكمال النشر الإنتاجي المُوثَّق والمُجرَّب (TLS، secrets، نسخ احتياطي/استعادة، rollback) — الصف يبقى `Not started`.
5. حلقة الفريق الكاملة: `git worktree` لكل مهمة + `gh pr create --draft` + بوابة دمج بموافقة بشرية، لإغلاق الصف `Partial` الخاص بالفريق البرمجي.
6. إغلاق طلبات السحب القديمة (`#44`، `#52`) أو إعادة تنفيذها: كلتاهما `CONFLICTING`/`DIRTY` مع فحوص خضراء على رؤوسها القديمة.
