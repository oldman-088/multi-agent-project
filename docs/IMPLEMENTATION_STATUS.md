# حالة التنفيذ — NEXUS AGENT OS

> **معرّف المهمة:** `AATM-069b35f2-4086-49aa-89ed-aa86cacfa76e` · **العامل:** Worker 5 — General Engineer
> **تاريخ الجرد:** 2026-12-01 (UTC) · **رأس القياس:** `bc299a42db4240c4a43e2cc0f31e663dc51713dc` على `main` (دمج PR #53).
> **مصدر هذه اللقطة:** قراءة الشجرة كاملة على هذا الرأس + إعادة تشغيل البوابات فعليًا (الأوامر ونتائجها في §5) + واجهة GitHub لطلبات السحب وحالات CI.
>
> هذا الملف هو **مصدر الحقيقة الوحيد** لحالة الشرائح والوثائق. كل جدولَي §1 و§2 هما المُدخل الذي يعيد `tests/ci/check-progress-report.mjs` حساب أرقامه ويقارنها بـ`docs/PROGRESS_REPORT.md`، فأي تغيير في الحالة يفرض تحديث التقرير في نفس الـ PR وإلا فشلت البوابة.
>
> **الحالات** وفق `docs/SPEC.md §3.3` و§11: `Complete` = موجود ومتاح ومغطى باختبار/بوابة ناجحة على هذا الرأس؛ `Partial` = تنفيذ موجود مع حد/تكامل/تحقق ناقص مذكور نصًا؛ `Not started` = غير منفَّذ في الشجرة؛ `Blocked` = يتوقف على متطلب غير متاح. **`Complete` لا تعني اكتمال المنتج**؛ إنها تخص النطاق المكتوب في الصف فقط، وتستند إلى مسار موجود + اختبار ناجح. لا تُحوَّل حالة إلى `Complete` لمجرد وجود واجهة أو ملف.

## 1. شرائح المنتج والاختبارات

| Feature | Status (Complete / Partial / Not started / Blocked) | Implementation path | Tests | Notes |
|---|---|---|---|---|
| Backend FastAPI entrypoint + health | Complete | `backend/app/main.py`, `backend/app/api/` | `tests/acceptance/`, `tests/test_spec_conformance.py`, CI `e2e` health wait | `/api/health` يجرب اتصال DB. حقل `bridge` فيه قيمة ثابتة `ok` ولا يثبت اتصال عملية جسر مستقلة. العقد يُصدَّر إلى `backend/openapi.json` و`docs/openapi.json` ويُفرض بـ`tests/test_openapi.py`. |
| إعداد المالك، تسجيل الدخول والجلسات | Complete | `backend/app/api/routes_auth.py`, `backend/app/api/deps.py`, `backend/app/core/security.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | كلمات المرور Argon2id، جلسات موقعة ومخزنة ببصمة، وcookie `HttpOnly`/`SameSite=Lax`. **لا `Secure` flag** في مساعد الـcookie (`docs/DEPLOYMENT.md §4`) ⇒ غير جاهز للنشر خلف HTTP عام. |
| عضوية المنظمة وRBAC والعزل بين المنظمات | Complete | `backend/app/api/deps.py`, `backend/app/models/` | `tests/test_spec_conformance.py` | تحقق اختبارات 401/403 وعزل الموارد كما هو موثق في `docs/SPEC_CONFORMANCE.md`. |
| وكلاء CRUD وإصدارات الإعداد | Complete | `backend/app/api/routes_agents.py`, `backend/app/models/` | acceptance وspec-conformance tests | متاح عبر API وواجهة الوكلاء؛ لا يعني runtime مستقلًا لكل نوع معرف. |
| المحادثات والتشغيلات والأحداث مع سجل DB وإعادة التشغيل | Partial | `backend/app/api/routes/events.py`, `backend/app/api/routes_runs.py`, `backend/app/services/event_service.py`, `backend/app/events/bus.py`, `backend/app/main.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | REST replay وWebSocket `/ws/runs/{run_id}` موجودان؛ fan-out اللحظي **داخل العملية** وليس ناقلًا متعدد النسخ (لا Redis/RabbitMQ مهيأ). اختبر التوسع/الاستعادة قبل نشر متعدد العمليات. |
| Native ReAct وخدمات الأدوات/السياسات/التدقيق | Complete | `backend/app/runtimes/native_react.py`, `backend/app/tools/gateway.py`, `backend/app/api/routes_ops.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | أدوات آمنة افتراضية وقرارات allow/ask/deny؛ بعض الأدوات مثل `knowledge_search` ترجع `not configured` عمدًا (طور P6 غير منفَّذ). |
| إيقاف الطوارئ | Complete | `backend/app/api/routes_ops.py`, `backend/app/runtimes/native_react.py`, UI shell | `tests/test_spec_conformance.py`, frontend component tests | الحالة محفوظة في DB، تمنع أعمالًا جديدة وتدعم التفريغ/المسح وفق الصلاحية؛ لا توجد إدارة عملية/خدمة خارج التطبيق. |
| SQLite async + Alembic schema | Complete | `backend/app/core/db.py`, `backend/alembic/` | CI `check`/`e2e`, acceptance tests, `tests/test_deployment_upgrade_rollback.py` | SQLite WAL مُعد. دورة `upgrade head → downgrade base → upgrade head` و`downgrade -1` تُنفَّذ فعليًا على قاعدة SQLite مؤقتة في البوابة. |
| PostgreSQL parity | Partial | `backend/app/core/db.py`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial_schema.py`, `tests/test_postgres_parity.py` | `tests/test_postgres_parity.py` (دورة `upgrade head → downgrade base → upgrade head` على PostgreSQL + مقارنة المخطط بـ SQLite وبـ ORM)؛ تُنفَّذ في مهمة `check` لأن CI يضبط `NEXUS_TEST_POSTGRES_URL` ويثبت الحزمة `[postgres]`، وتُتخطّى محليًا بسبب مُسجَّل (`9` تخطيات في هذه الجلسة) | **ملاحظة إصلاح (2026-12-01):** كان هذا الصف يبدو `Partial` فقط بسبب نقص نشر إنتاجي، لكن مهمة `check` في CI كانت **حمراء فعلًا** على `bc299a4` بـ`ModuleNotFoundError: No module named 'psycopg'` في `apps/backend/tests/test_claims.py`: الحزمة `postgres` في `pyproject.toml` كانت تحمل `asyncpg` وحده، بينما SQLAlchemy 2.1 يحل `postgresql://` إلى **`psycopg` v3** (لا `psycopg2`) و`apps/backend/migrations/env.py` يعيد كتابة الرابط إلى `postgresql+psycopg://`. أُضيف `psycopg[binary]` إلى الحزمة، وهو نفس ما يعتمده `apps/backend/pyproject.toml` أصلًا. **مُتحقَّق فعليًا في CI على PostgreSQL 16**: `upgrade head` ينشئ 22 جدولًا + `alembic_version`، و`downgrade base` يسقط جداول التطبيق، ثم `upgrade head` ينجح ثانية؛ المخطط بعد الترقية مطابق لِـ`Base.metadata` عمودًا بعمود ولِـ SQLite. الفرق الوحيد فهارس PostgreSQL الضمنية لقيود UNIQUE الأربعة، وهي مُثبَّتة بالاسم في الاختبار. **ما لا يزال ناقصًا:** لا نشر إنتاج على PostgreSQL (نسخ احتياطي/استعادة/TLS)، و`upgrade head` على قاعدة إنتاجية تحتوي بيانات فعلية غير مُختبَر، و`downgrade -1` على PostgreSQL نفسه غير منفَّذ. |
| واجهة API موحدة لموصلات النماذج + Ollama/OpenAI-compatible | Partial | `backend/app/connections/` | `tests/test_provider_routing.py`, `tests/acceptance/test_full_flow.py`؛ لا اختبار مزوّد حيّ مسجَّل | Ollama يقرأ أرقام الاستخدام فقط من رد HTTP فعلي؛ المسار الحتمي لا يبلّغ usage. `OpenAICompatibleConnection` مُنشئ حتمي للاختبار لا ينفذ نداء HTTP. لا اختبار اتصال حي لمزوّد خارجي، و`Claude`/باقي المزوّدين غير موصولين بحساب حقيقي. |
| Bridge service: الاقتران، states، queue، revocation وprotocol | Partial | `integrations/browser_bridge/`, `backend/app/api/routes_connections.py` | `tests/test_browser_bridge_app.py` (على المقبس)، `tests/e2e/spec_bridge_ws_journey.spec.ts`، `tests/e2e/spec_connections_journey.spec.ts` | مشغّل WebSocket مستقل عامل في `integrations/browser_bridge/src/app.py`: اقتران فوق المقبس، طابور لكل علامة مع إعادة سحب، `GET_ADAPTER` من السجل الحي، وإعادة إثبات الجلسة عند كل إطار، مع `GET /health` و`GET /diagnostics/logs`. **ما لم يُثبت:** تشغيل المشغّل كخدمة نظام على المضيف (systemd) غير موثَّق ولا مُسلَّم. **وحالة E2E حمراء:** انظر §4 — الرحلة 11 تفشل في CI على هذا الرأس. |
| Userscript داخل صفحات المزود | Partial | `integrations/userscript/src/` (حزمة مبنية في `integrations/userscript/dist/nexus.user.js`)، `integrations/userscript/adapters/*.yaml`، `integrations/mock-provider/` | `npm run test:userscript` (**155 اختبارًا ناجحًا في 9 ملفات** — قياس هذه الجلسة)، `npm run typecheck:userscript`، `tests/test_userscript_bundle.py` | دورة إرسال/قراءة جواب مُثبتة في jsdom على هيكل صفحة mock provider: عميل الجسر (loopback فقط)، معالج الرسائل، مدير الطلبات بمفاتيح idempotency، نبض القلب، إعادة الاتصال بـbackoff أسي، قارئ بث عبر MutationObserver، أوامر وضع الوكيل عبر `src/core/agent-commands.ts`، والأخطاء الثمانية المنمّطة. **لم يُثبت** تشغيل الحزمة داخل Tampermonkey حقيقي. الملف القديم `integrations/userscript/nexus_bridge.user.js` باقٍ كما هو (لم يُحذف). |
| YAML adapter validation/registry | Partial | `integrations/userscript/adapters/`, `integrations/browser_bridge/adapters.py`, routes في `backend/app/api/routes_connections.py` | backend tests + فحص مخطط userscript | مخطط JSON والتحقق والإصدارات/rollback موجودة، ومجلدا `generic.yaml`/`mock.yaml` ملتزمان؛ لا اختبار مع مزوّد حقيقي. |
| واجهة الويب ومسارات الصفحات الأساسية | Partial | `frontend/src/App.tsx`, `frontend/src/pages/` | Vitest (**141 اختبارًا في 14 ملفًا** — قياس هذه الجلسة) + `tsc --noEmit` + `npm run build` + Playwright في CI | الشاشات: Command Center، First-Run/Login، Chat، Agents، Connections، Runs، Approvals. تظل بعض حالات التفاعل والتكامل مشروطة بمزوّد فعلي؛ و`apps/web` هيكل جزئي غير موصول. |
| العربية/الإنجليزية/الفارسية، RTL/LTR، مظهر فاتح/داكن | Partial | `frontend/src/i18n/`, `frontend/src/styles.css`، `tests/a11y/`, `docs/screenshots/a11y/` | `frontend/src/__tests__/a11y-snapshot-gate.test.ts`، `tests/ci/check-a11y-snapshots.mjs` (**29 فحصًا ناجحًا**)، `tests/ci/check-i18n-gate.mjs` (**37 فحصًا ناجحًا**)، CI `a11y`، `tests/test_i18n_accessibility.py` | القواميس والاتجاهات والتبديل موجودة، وفحص axe/WCAG يغطي كل الصفحات في اللغات الثلاث بلا انتهاكات critical/serious، ولقطات RTL/LTR ملتزمة: **7 لقطات `ar` + 7 `en` + 2 `fa`** في `docs/screenshots/a11y/`. مهمة CI مستقلة `a11y` تُعيد تشغيل axe والرسم في Chromium حقيقي. يبقى: لا مقارنة بكسل ولا مقاسات شاشة متعددة. |
| Playwright user journeys | Partial | `tests/e2e/*.spec.ts`, `playwright.config.ts`, CI | `npx playwright test` — `--list` يعدّ **88 اختبارًا في 8 ملفات** (44 حالة × مشروعان `chromium`/`mobile-chrome`) | الرحلات مكتوبة ومهيأة وتُشغَّل في CI. **على هذا الرأس مهمة `e2e` حمراء**: الرحلة 11 (Connection Manager) تفشل في المشروعين بادعاء `exactly one new device must be paired` — انظر §4. لا يجوز وصف الرحلات بأنها كلها خضراء. |
| جودة Python (`scripts/check.sh`) | Complete | `scripts/check.sh`, `pyproject.toml` | `bash scripts/check.sh` (**`CHECK PASSED`**؛ 789 ناجحًا، 11 متخطًّى، 4 xfail — قياس هذه الجلسة) | ruff check + ruff format + mypy strict + pytest على قائمة أهداف صريحة. لا يغطي TypeScript ولا E2E. |
| خط CI | Complete | `.github/workflows/ci.yml`, `tests/ci/` | `node tests/ci/check-ci-workflow.mjs` (**50 فحصًا ناجحًا**)؛ `node tests/ci/check-a11y-snapshots.mjs` (29)؛ `node tests/ci/check-i18n-gate.mjs` (37) | **7 وظائف**: `validate`, `typecheck`, `check`, `run_qa_checks`, `e2e`, `a11y`, `containers`. `e2e` و`a11y` يفشلان أو يمرّان بحسب الرأس؛ انظر §4 للحالة الفعلية على رأس القياس. |
| توزيع/نشر production، TLS/secret manager ونسخ احتياطي | Not started | `docs/DEPLOYMENT.md §5`, `docs/RUNBOOK.md` | — | **الكومة المحلية بالحاويات مُسلَّمة ومُختبَرة في CI** (`docker-compose.yml` + `infrastructure/docker/*.Dockerfile` + `tests/acceptance/test_container_config.py`)، لكن *النشر الإنتاجي* غير منفَّذ: لا TLS داخل الشجرة، لا سجل صور/توقيع، لا نسخ احتياطي/استعادة مُجرَّبان، ولا `downgrade -1` على PostgreSQL. المنافذ على `127.0.0.1` فقط. |
| فريق برمجي كامل (manager → workers → draft PR → human merge) | Partial | `backend/app/orchestrator/{dag,scheduler,qa}.py`, `orchestrator/{engine,manifest,scheduler,state}.py`, `apps/backend/app/workflows/` | `tests/orchestrator/`, `apps/backend/tests/` (**150 اختبارًا** للشريحة)، `run_qa_checks` في CI | DAG وتخطيط بلا تعارض ومطالبات ذرّية وبوابة مراجعة وقياس حدود/دوائر أخطاء — كلها مُختبَرة داخل العملية. **غير منفَّذ:** إنشاء `git worktree` فعلي لكل مهمة، و`gh pr create --draft`، والدمج بعد موافقة بشرية — `grep -c "gh pr create"` في `orchestrator/*.py` و`backend/app/orchestrator/*.py` = **0**. |
| OpenAPI export مُلتزم | Complete | `backend/openapi.json`, `docs/openapi.json`, `scripts/export_openapi.py` | `tests/test_openapi.py` (تطابق الملف مع التطبيق الحيّ + لا أسرار) | **49 مسارًا**. أُعيد توليده في هذه الجلسة لأن نسخة `main` كانت متقادمة (تفاصيل §4). الملفان متطابقان حرفيًا. |
| Desktop/Electron shell (التغليف) | Not started | `docs/SPEC.md §4.1` (هدف) | — | لا `electron` في `package.json` (0 مطابقة) ولا مجلد `apps/desktop`. تبعية `npm run desktop` في DoD المرحلة P2 غير متوفرة. |
| MCP + schedules/knowledge (طور P6) | Not started | `docs/SPEC.md §6` (هدف) | — | لا حزم `memory`/`knowledge`/`mcp`/`schedules` تحت `backend/app/`؛ `knowledge_search` يعيد `not configured` عمدًا، ولا جدولة. |

## 2. حالة وثائق §11

| Document | Status | Implementation path | Verification / Tests | Notes |
|---|---|---|---|---|
| Installation instructions | Complete | `docs/INSTALL.md` | `tests/ci/check-required-docs.mjs` | أوامر محلية وإعداد آمن بلا قيم أسرار. |
| Development guide | Complete | `docs/DEVELOPMENT.md` | `tests/ci/check-required-docs.mjs` | يطابق الوظائف السبع في CI ومسارات المستودع. |
| Development session log | Complete | `docs/DEVELOPMENT_LOG.md` | `tests/ci/check-required-docs.mjs` | يسجل البيئة والاختبارات الحقيقية وحدود كل جلسة، ومنها جلسة هذا التحديث. |
| Implementation status | Complete | `docs/IMPLEMENTATION_STATUS.md` | `tests/ci/check-progress-report.mjs`, `tests/ci/check-required-docs.mjs` | هذا الملف؛ يفرّق بين أجزاء التنفيذ وحالة المنتج ويتضمن المسارات والاختبارات والقيود. |
| UI guide | Complete | `docs/UI_GUIDE.md` | `tests/ci/check-required-docs.mjs`, `tests/ci/check-a11y-snapshots.mjs` | يشرح الرموز وRTL والمسارات، ويسمّي لقطات `docs/screenshots/a11y/` كمصدر الحقيقة ويعلن ما لا تثبته. |
| Deployment guide | Complete | `docs/DEPLOYMENT.md` | `tests/ci/check-required-docs.mjs`, `tests/test_deployment_config.py` | يفرّق بين التشغيل المحلي بالحاويات والنشر الإنتاجي، ويسجّل TLS/registry/backup كغير مسلَّمة. |
| Security review | Complete | `docs/security/REVIEW.md` | `tests/ci/check-required-docs.mjs` | مراجعة مكتبية محدودة مؤرخة؛ ليست pentest ولا اعتمادًا أمنيًا. |
| Security policy/threat model | Complete | `docs/security/SECURITY.md` | `tests/ci/check-required-docs.mjs` | حدود/إجراءات وأعمال باقية وفق `docs/SPEC.md §3.2`. |
| Adapters / Protocol / System design / Technical decisions / Source-code reuse / Dependency audit / Architecture research | Complete | `docs/ADAPTERS.md`, `docs/PROTOCOL.md`, `docs/SYSTEM_DESIGN.md`, `docs/TECHNICAL_DECISIONS.md`, `docs/SOURCE_CODE_REUSE_AUDIT.md`, `docs/DEPENDENCY_AUDIT.md`, `docs/ARCHITECTURE_RESEARCH.md` | `tests/ci/check-required-docs.mjs` (جدول §11 يقارن المسارات بالشجرة) | سبع وثائق مسلَّمة فعليًا في الشجرة. **قيد صادق:** وثيقتا P0 (`ARCHITECTURE_RESEARCH.md` و`SOURCE_CODE_REUSE_AUDIT.md`) لا تحتويان عنوان URL ولا commit SHA واحدًا (`grep` = 0)، خلافًا لشرط `docs/SPEC.md §6 P0`؛ الوثيقة موجودة لكن محتواها لا يستوفي DoD المرحلة (انظر §3). |
| OpenAPI artifact | Complete | `docs/openapi.json`, `backend/openapi.json` | `tests/test_openapi.py` | كان `Not started` في اللقطة السابقة؛ صار ملتزمًا ومُطابقًا للتطبيق الحيّ بعد إعادة توليده في هذه الجلسة. |

## 3. منظور المراحل (`docs/SPEC.md §6`) وما لا يستوفيه الرأس

هذه ليست تكرارًا لـ§1: صفوف §1 تقيس **وجود الشريحة**، ورؤوس §6 تقيس **DoD المرحلة**. الفارق بينهما هو سبب أن نسبة الجدول 73% ونسبة المراحل 31%.

| المرحلة | الحالة | سبب عدم استيفاء DoD (بدليل على هذا الرأس) |
|---|---|---|
| P0 بحث المعماري | Partial | الوثائق السبع موجودة، لكن `docs/ARCHITECTURE_RESEARCH.md` و`docs/SOURCE_CODE_REUSE_AUDIT.md` فيهما **0** عنوان `https?://` و**0** نمط commit SHA، والمواصفة تشترط تسجيل URL وSHA لكل مرجع. |
| P1 بنية الجلسة + هيكل التطبيق | Partial | `integrations/mock-provider/` موجود (`index.html`, `mock.js`) والحزمة مغطاة بـ155 اختبار jsdom، لكن لا دليل تشغيل داخل Tampermonkey حقيقي ولا مستمع جسر كخدمة نظام. |
| P2 النواة (MVP) | Partial | نواة كاملة ومُختبَرة، لكن DoD ينص حرفيًا على «`npm run desktop` أو `docker compose up` من بداية نظيفة»؛ `npm run desktop` غير موجود (لا Electron)، و`docker compose up` موجود ومُختبَر في CI لكنه لا يخدم مسار سطح المكتب. |
| P3 الفريق البرمجي والناقل | Partial | DAG وجدولة ومطالبات وبوابة مراجعة مُختبَرة داخل العملية؛ **حلقة `git worktree` → draft PR → دمج بموافقة بشرية غير منفَّذة**. |
| P4 محرك سير العمل | Partial | `apps/backend/app/workflows/` (13 وحدة) و`docs/WORKFLOWS.md` و150 اختبارًا مسلَّمة ومُصدرة في `run_qa_checks`؛ **Studio/المحرر البصري و`packages/contracts` غير موجودين** (`packages/` غير موجود). |
| P5 التنفيذ المحاصر | Blocked | `docs/SPEC.md §6 P5` ينص: إذا كان Docker غير متاح فأبلغ المرحلة blocked؛ لا تزوّرها. لا sandbox بعزل حدود CPU/ذاكرة/شبكة في الشجرة. الكومة الحاوية محلية وليست عزلًا. |
| P6 الذاكرة/المعرفة/MCP/الجدولة/الرصد | Not started | لا `backend/app/memory`، ولا `knowledge`، ولا `mcp`، ولا `schedules`؛ `knowledge_search` يعيد `not configured`. |
| P7 محوّلات اختيارية + تحصين + تغليف | Partial | مراجعة الأمان ووثائق النشر مُسلَّمة؛ لا محوّلات CrewAI/AutoGen/Agno/CAMEL، لا Electron موقّع، لا OpenTelemetry. |

**المجموع:** `Complete` = 0 · `Partial` = 6 · `Not started` = 1 · `Blocked` = 1 ⇒ **3.0 من 8 = 38%**. (اللقطة السابقة: 2.5/8 = 31%، لأن P4 انتقل من `Not started` إلى `Partial` بإدماج PR #53.)

## 4. حالتان حمراوان على رأس القياس (§4.1 و§4.2) — تُسجَّلان ولا تُخفَيان

### 4.1 مهمة `check` كانت حمراء بسبب عقد OpenAPI متقادم — أُصلحت في هذا الفرع

حالة CI على `bc299a4` (run `46590711183`): **`Check script (quality gate)` = failure**. السبب الفعلي أُعيد إنتاجه محليًا وليس تخمينًا:

```
FAILED tests/test_openapi.py::test_exported_openapi_matches_live_app
AssertionError: backend/openapi.json is out of sync with backend/app/main.py
```

`backend/openapi.json` الملتزم كان أقدم من الكود: ينقصه `description` لمسارَي `/api/agents` و`/api/conversations/{conversation_id}/messages`، ويحمل `operationId` قديمًا `send_message_…` بدل `send_chat_message_…` و`tags: [runs, conversations]` بدل `[conversations, chat]`، و`summary: Send Message` بدل `Send Chat Message`. أُعيد التوليد بـ`python scripts/export_openapi.py` (49 مسارًا) ونُسخ إلى `docs/openapi.json` ليبقى الملفان متطابقين. **هذا إصلاح حقيقي لدَرِيفتَين فعليتين، لا تحديثًا تجميليًا.**

### 4.2 مهمة `e2e` حمراء بعيب منتج في الرحلة 11 — **لم تُصلح** (خارج نطاق التوثيق)

من تشخيص GitHub (annotations للـjob `142448093396`): الرحلتان الفاشلتان الوحيدتان في تلك المهمة هما الرحلة 11 في المشروعين:

```
tests/e2e/spec_connections_journey.spec.ts:106
2) [mobile-chrome] … 1) [chromium] › Journey 11 — Connection Manager
Error: exactly one new device must be paired
  expect(received).toBe(expected)
```

أي أن **88 اختبار Playwright** تُجمع، و**86** تمرّ، و**2** تفشل (الرحلة 11 × مشروعان). الباقي المتعلّق بهذه الحالة: PR مفتوح #74 (`AATM-dabc8565`) يعالج هذا العيب تحديدًا مع تعارضات أخرى في رحلات الجسر، ولم يُدمج عند كتابة هذه الوثيقة. **لا تُعالج هذه الوثيقة العيب** (المهمة توثيقية)، ولا يجوز أن يقرأ المشغّل «88 اختبارًا» كأنها كلها خضراء.

### 4.3 حقيقة الطابور: طلب آخر بالمهمة نفسها

PR #72 مفتوح بعنوان مطابق لوصف هذه المهمة (`AATM-73d02a27`) ويعدّل نفس الملفات الأربعة. هذا العمل مستقل عنه ومبني على `main` الحالي؛ من يدمج يجب أن يختار نسخة واحدة لا أن يدمج الاثنين فوق بعضهما، لأن التعديلين سيتعارضان على نصوص مشتركة.

## 5. الأدلة التشغيلية (أوامر نُفِّذت فعلًا في هذه الجلسة على `bc299a4` + تعديلات هذا الفرع)

البيئة: Linux x86_64 · Python 3.11.2 (`.venv` من `pip install -e ".[test]"`) · Node v22.22.3 · npm 10.9.8. لا Docker ولا متصفحات Playwright في هذه الساندبوكس (تنزيل Chromium يفشل).

| البوابة | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجودة الكاملة (`scripts/check.sh`) | `bash scripts/check.sh` | `CHECK PASSED` — بعد إصلاح §4.1 |
| ruff check | `ruff check orchestrator backend integrations apps/backend tests` | `All checks passed!` |
| ruff format | `ruff format --check …` | `127 files already formatted` |
| mypy strict | `mypy orchestrator backend integrations apps/backend/app` | `Success: no issues found in 76 source files` |
| pytest الكامل | نفس قائمة أهداف `check.sh` | **789 passed, 11 skipped, 4 xfailed** في 77.82s |
| سبب التخطي الغالب | `-rs` | 9 تخطيات: `NEXUS_TEST_POSTGRES_URL` غير مضبوط (8) + `asyncpg` غير مثبت (1، لأن الحزمة `[postgres]` غير مثبتة محليًا) |
| التخطي الأخير | `-rs` | `tests/test_spec_conformance.py:1040` — `NEXUS_BASE_URL is not set; no live backend to probe (recorded skip)` |
| Vitest | `npx vitest run` | **141 passed / 14 ملفًا** |
| TypeScript | `npx tsc --noEmit` | exit 0 بلا مخرجات |
| بناء الإنتاج | `npm run build` | نجاح — `frontend/dist` (JS 220.95 kB، CSS 5.14 kB) |
| اختبارات userscript | `npm run test:userscript` | **155 passed / 9 ملفات** |
| بوابة الوثائق التشغيلية | `node tests/ci/check-delivery-docs.mjs` | **54 passed, 0 failed** |
| بوابة الوثائق المطلوبة | `node tests/ci/check-required-docs.mjs` | **53 passed, 0 failed** |
| بوابة تقرير التقدّم | `node tests/ci/check-progress-report.mjs` | **107 passed, 0 failed** |
| مدقق CI | `node tests/ci/check-ci-workflow.mjs` | **50 passed, 0 failed** |
| مدقق لقطات a11y | `node tests/ci/check-a11y-snapshots.mjs` | **29 passed, 0 failed** |
| بوابة i18n/a11y | `node tests/ci/check-i18n-gate.mjs` | **37 passed, 0 failed** |
| E2E محليًا | `npx playwright test` | **لم يُنفَّذ** — تنزيل Chromium يفشل في هذه الساندبوكس؛ الدليل من CI فقط |
| E2E جمع الاختبارات | `npx playwright test --list` | **88 tests in 8 files** |
| الحاويات محليًا | `docker compose config` | **لم يُنفَّذ** — لا Docker في الساندبوكس؛ الدليل من مهمة `containers` في CI |

## 6. أولويات العمل التالية

1. **إصلاح الرحلة 11** (§4.2): إمّا دمج PR #74 أو إصلاح مستقل، وإلا بقي `e2e` أحمر وكل وصف للرحلات ناقص.
2. **تصحيح `docs/ORCHESTRATION.md §5.1`:** السجل 18 صفًّا بحالة `ready` = 16 و`done` = 1 فقط، بينما GitHub يظهر **45 طلبًا مدمجًا**؛ السجل متأخر بنحو 44 عملًا. هذا ملف منفصل عن نطاق هذه المهمة (عقد سجل المهام) ويحتاج مهمته الخاصة.
3. **حسم تكرار الطلب:** PR #72 (#72 vs #73/#74) — اختيار نسخة واحدة وتوحيدها.
4. إغلاق 4 طلبات مفتوحة: اثنان `CONFLICTING` (#44، #52) وثلاثة أخرى (#71، #73، #74) بحاجة قرار.
5. باقي المسار الفني غير متغيّر: حلقة `git worktree`/draft PR، ثم sandbox الطور P5، ثم P6 (ذاكرة/معرفة/MCP/جدولة)، ثم نشر إنتاجي موثَّق (TLS، أسرار، نسخ احتياطي مُجرَّب).

## API route correspondence (AATM fe0e143b)

This repository uses `backend/`, not `apps/backend/`, and retains its established
flat router modules. The requested agent and run route modules correspond to
`backend/app/api/routes_agents.py` and `backend/app/api/routes_runs.py` respectively.
The independently mounted REST event replay router is
`backend/app/api/routes/events.py`; WebSocket replay remains in `backend/app/main.py`.
`backend/app/services/resource_access.py` enforces role and tenant checks for these
resources and approvals. The in-process live event bus is not a multi-process broker.

## API route correspondence (AATM d3daa0d6)

Same `backend/` mapping as above: the requested `apps/backend/app/api/routes/events.py`
corresponds to `backend/app/api/routes/events.py`, which is now the standalone events
route module. It carries `events_router` — both event routes (`GET /api/runs/{id}/events`
and the organization stream `GET /api/events`, each with the exclusive `after_sequence`
replay cursor) — instead of leaving the events surface inside `routes_conformance.py` /
`routes_runs.py`. Event creation stays in the same-transaction outbox write
(`event_service.append_event`) that the state-changing routes perform. WebSocket replay
remains in `backend/app/main.py`. Test suites generate every login and key per run
(`secrets.token_urlsafe` / `token_hex`, `base64.urlsafe_b64encode(os.urandom(32))` for
the Fernet key; the Playwright owner login is generated in `playwright.config.ts` and
shared via `NEXUS_E2E_OWNER_PASSWORD`), so no test carries a credential-like literal.
