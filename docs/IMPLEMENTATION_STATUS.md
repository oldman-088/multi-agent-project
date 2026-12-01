# حالة التنفيذ — NEXUS AGENT OS

> **مصدر هذه اللقطة:** معاينة الشجرة المحلية على الرأس `7d2642929668ccd1b1d087e9afdf5515daab9d7e` قبل إضافة وثائق هذه المهمة. تاريخ الجرد: 2026-11-29. **تحديث `AATM-bdc75989` (2026-11-30):** صفّ «PostgreSQL parity» فقط أُعيد قياسه على PostgreSQL 16.2 فعلي عبر `tests/test_postgres_parity.py`، ونُقلت الملاحظة من «لم أتحقق من migration round-trip» إلى نتيجة مُتحقَّقة بنطاقها المحدد؛ بقية الجدول لم تُعَد قياسها على هذا الرأس. لا تعني حالة `Complete` اكتمال المنتج كله؛ إنها تخص النطاق المكتوب في الصف وتستند إلى مسار موجود واختبار/بوابة موثقة. نجح CI للـ PR #22 على commits `7b47d9f` و`fe5d02f` (4/4 jobs في كليهما؛ راجع `docs/DEVELOPMENT_LOG.md`)، وأي تحديث لاحق للوثائق يستلزم إعادة فحص check run للرأس الحالي.
>
> **الحالات** وفق `docs/SPEC.md §3.3` و§11: `Complete` = موجود ومتاح ومغطى باختبار ناجح؛ `Partial` = تنفيذ موجود مع حد/تكامل/تحقق ناقص؛ `Not started` = غير منفذ في الشجرة؛ `Blocked` = يتوقف على متطلب غير متاح. لا تُحوّل حالة إلى Complete لمجرد وجود واجهة أو ملف.

## 1. شرائح المنتج والاختبارات

| Feature | Status (Complete / Partial / Not started / Blocked) | Implementation path | Tests | Notes |
|---|---|---|---|---|
| Backend FastAPI entrypoint + health | Complete | `backend/app/main.py`, `backend/app/api/` | `tests/acceptance/`, `tests/test_spec_conformance.py`, CI `e2e` health wait | `/api/health` يجرب اتصال DB؛ حقل bridge فيه قيمة ثابتة `ok` ولا يثبت اتصال عملية جسر مستقلة. |
| إعداد المالك، تسجيل الدخول والجلسات | Complete | `backend/app/api/routes_auth.py`, `backend/app/api/deps.py`, `backend/app/core/security.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | كلمات المرور Argon2id، جلسات موقعة ومخزنة ببصمة، وcookie HttpOnly/SameSite=Lax؛ لا يوجد `Secure` flag ظاهر في cookie helper، ولذلك لا يُعدّ جاهزًا للنشر خلف HTTP عام. |
| عضوية المنظمة وRBAC والعزل بين المنظمات | Complete | `backend/app/api/deps.py`, `backend/app/models/` | `tests/test_spec_conformance.py` | تحقق اختبارات 401/403 وعزل الموارد كما هو موثق في `docs/SPEC_CONFORMANCE.md`. |
| وكلاء CRUD وإصدارات الإعداد | Complete | `backend/app/api/routes_agents.py`, `backend/app/models/` | acceptance وspec-conformance tests | متاح عبر API وواجهة الوكلاء؛ لا يعني runtime مستقلًا لكل نوع معرف. |
| المحادثات والتشغيلات والأحداث مع سجل DB وإعادة التشغيل | Partial | `backend/app/api/routes/events.py`, `backend/app/api/routes_runs.py`, `backend/app/services/event_service.py`, `backend/app/events/bus.py`, `backend/app/main.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | REST replay وWebSocket موجودان؛ fan-out اللحظي داخل العملية وليس ناقلًا متعدد النسخ. اختبر التوسع/الاستعادة قبل نشر متعدد العمليات. |
| Native ReAct وخدمات الأدوات/السياسات/التدقيق | Complete | `backend/app/runtimes/native_react.py`, `backend/app/tools/gateway.py`, `backend/app/api/routes_ops.py` | `tests/acceptance/`, `tests/test_spec_conformance.py` | توجد أدوات آمنة افتراضية وقرارات allow/ask/deny؛ بعض الأدوات مثل `knowledge_search` ترجع `not configured` عمدًا. |
| إيقاف الطوارئ | Complete | `backend/app/api/routes_ops.py`, `backend/app/runtimes/native_react.py`, UI shell | `tests/test_spec_conformance.py`, frontend component tests | الحالة محفوظة في DB، تمنع أعمالًا جديدة وتدعم التفريغ/المسح وفق الصلاحية؛ لا توجد إدارة عملية/خدمة خارج التطبيق. |
| SQLite async + Alembic schema | Complete | `backend/app/core/db.py`, `backend/alembic/` | CI `check`/`e2e`, acceptance tests | SQLite WAL مُعد. التحقق المحلي يتطلب تشغيل migrate صراحةً. |
| PostgreSQL parity | Partial | `backend/app/core/db.py`, `backend/alembic/env.py`, `backend/alembic/versions/0001_initial_schema.py`, `tests/test_postgres_parity.py` | `tests/test_postgres_parity.py` (دورة `upgrade head → downgrade base → upgrade head` على PostgreSQL + مقارنة المخطط بـ SQLite وبِـ ORM)؛ تُنفَّذ في مهمة `check` عند تعيين `NEXUS_TEST_POSTGRES_URL`، وتُتخطّى بسببه المُسجَّل عند غيابه | **مُتحقَّق فعليًا** على PostgreSQL 16.2: `upgrade head` أنشأ 22 جدولًا + `alembic_version`، و`downgrade base` أسقط كل جداول التطبيق وأبقى `alembic_version`، ثم `upgrade head` نجح ثانية؛ المخطط بعد الترقية مطابق لِـ `Base.metadata` عمودًا بعمود (النوع/عدم السماحية/المفتاح الأساسي) ولِـ SQLite (الفهارس/قيود UNIQUE/المفاتيح الأجنبية و`ON DELETE`)؛ الفرق الوحيد بين اللهجتين هو فهارس PostgreSQL الضمنية لقيود UNIQUE الأربعة التي لا تُنشئ لها الهجرة فهرسًا صريحًا (`organizations_slug_key`، `browser_devices_credential_hash_key`، `uq_org_member_org_user`، …) وهي مُثبَّتة بالاسم في الاختبار، ودورة ORM صغيرة (server_default وJSON وUNIQUE و`ON DELETE CASCADE`) نجحت. **ما لا يزال ناقصًا:** لا نشر إنتاج على PostgreSQL (نسخ احتياطي/استعادة/TLS)، و`upgrade head` على قاعدة حاوية تحتوي بيانات فعلية غير مُختبَر، و`NEXUS_TEST_POSTGRES_URL` غير مضبوط على أي مضيف افتراضي. |
| واجهة API موحدة لموصلات النماذج + Ollama/OpenAI-compatible | Partial | `backend/app/connections/`, `backend/app/api/routes_connections.py` | `tests/acceptance/test_full_flow.py`, `tests/test_spec_compliance.py` (C1/C2 بعد إزالة xfailsهما في AATM-5375bb79) | قدرات §4.4 تعرض الحقول الثمانية كلها بمفردات الحالة (`max_concurrency`/`max_prompt_characters` من نوع حالة، بلا أرقام). إقرار شروط نقل المتصفح يُحفظ مرة واحدة على نطاق المالك (`SystemState: browser_terms_ack:{org}`) وترثه الاتصالات اللاحقة. Ollama يقرأ أرقام الاستخدام فقط من رد HTTP فعلي؛ المسار الحتمي لا يبلّغ usage. `OpenAICompatibleConnection` مُنشئ مؤقت حتمي لا ينفذ نداء HTTP؛ قدراته غير مدعومة/غير متحقق منها وusage=null، ولا يجوز استخدامه كمزود إنتاجي. لا يوجد اختبار اتصال حي لمزود خارجي. |
| Bridge service: الاقتران، states، queue، revocation وprotocol | Partial | `integrations/browser_bridge/`, `backend/app/api/routes_connections.py` | `tests/acceptance/`, backend service tests، `tests/test_browser_bridge_app.py` (20 اختبارًا على المقبس)، `tests/e2e/spec_bridge_ws_journey.spec.ts` (Journey 13 على عملية جسر حقيقية، 88 ناجحًا في متصفح فعلي بوظيفة `e2e` من CI) | خدمة Python داخل العملية **ومشغّل WebSocket مستقل عامل** في `integrations/browser_bridge/src/app.py`: اقتران فوق المقبس، طابور انتظار لكل علامة مع إعادة سحب/إعادة محاولة، `GET_ADAPTER` من السجل الحي، وإعادة إثبات الجلسة (إلغاء/انتهاء) عند كل إطار، مع `GET /health` و`GET /diagnostics/logs`. **ما لم يُثبت:** الجسر الخلفي والواجهة يستدعيان `send_prompt` داخل نفس العملية (`backend/app/api/state.py`)؛ تشغيل مشغّل 8765 كعملية منفصلة يعني أن على المالك تشغيل الواجهة والخلفية في تلك العملية أو إضافة قنطرة HTTP بينهما — لم تُسلَّم ولم تُوثَّق كعقد (انظر `docs/DEPLOYMENT.md §6` بند 2). |
| Userscript داخل صفحات المزود | Partial | `integrations/userscript/src/` (Vite-free bundle في `integrations/userscript/dist/nexus.user.js`)، `integrations/userscript/adapters/*.yaml`، `integrations/mock-provider/` | `npm run test:userscript` (155 اختبار jsdom عبر 9 ملفات)، `npm run typecheck:userscript`، `tests/test_userscript_bundle.py` (11 اختبار عقد مع الجسر) | دورة إرسال/قراءة جواب مُثبتة في jsdom على هيكل صفحة mock provider: عميل الجسر (loopback فقط)، معالج الرسائل، مدير الطلبات مع مفاتيح idempotency، نبض القلب، إعادة الاتصال بـ backoff أسي، قارئ بث عبر MutationObserver (مثبت أنه يرسل مقاطع `RESPONSE_DELTA` أثناء التوليد)، أوامر وضع الوكيل التسعة عبر واجهة الصفحة المرئية (`src/core/agent-commands.ts`)، والأخطاء الثمانية المنمّطة (`SELECTOR_NOT_FOUND`، `SESSION_EXPIRED`، `UNCERTAIN_SUBMISSION` مغطاة صريحًا). adapters كبيانات YAML مع تحقق مخطط، و`PERMISSIONS.md`. **لم يُثبت** تشغيل الحزمة داخل Tampermonkey حقيقي ولا رحلة Playwright على mock provider؛ دليل المتصفح يُشغّل `addInitScript` فقط عند إضافة رحلة E2E. الملف القديم `nexus_bridge.user.js` بقي كما هو (لم يُحذف). |
| YAML adapter validation/registry | Partial | `integrations/browser_bridge/adapters.py`, routes في `backend/app/api/routes_connections.py` | backend tests | مخطط JSON والتحقق والإصدارات/rollback موجودة؛ لا مجلد ملفات YAML adapters مستقل ولا اختبار مع موفر حقيقي. |
| واجهة الويب ومسارات الصفحات الأساسية | Partial | `frontend/src/App.tsx`, `frontend/src/pages/` | Vitest + TypeScript + Vite build + Playwright suite في CI عند توفر stack | الشاشات: dashboard/login, chat, agents, connections, runs, approvals. تظل بعض حالات التفاعل والتكامل مشروطة بخلفية ومزود فعلي. |
| العربية/الإنجليزية/الفارسية، RTL/LTR، مظهر فاتح/داكن | Partial | `frontend/src/i18n/`, `frontend/src/styles.css`، `tests/a11y/`, `docs/screenshots/a11y/` | `frontend/src/__tests__/spec-ui-and-journeys.test.tsx`، `frontend/src/__tests__/accessibility.test.tsx`، `frontend/src/__tests__/a11y-snapshot-gate.test.ts`، `tests/ci/check-a11y-snapshots.mjs`، CI `a11y`، `tests/test_i18n_accessibility.py`، اختبارات الصفحات | dictionaries واتجاهات/تبديل موجودة، وفحص axe/WCAG يغطي كل الصفحات في اللغات الثلاث بلا انتهاكات critical/serious. **`AATM-de3c75f2`:** لقطات RTL/LTR ملتزمة لكل شاشة (`ar`/`en` + `fa` لشاشتين) مع مهمة CI مستقلة `a11y` تُعيد تشغيل axe والرسم في Chromium حقيقي على كل push/PR، ومدقق جرد بلا متصفح في مهمة `validate`. الحزمة لم تُشغّل محليًا في جلسة الإضافة (لا متصفح في بيئة التسليم) لكنها **نجحت في CI على رأس PR #62** (مهمة `a11y`، run `46471202490`). يبقى: لا مقارنة بكسل ولا مقاسات شاشة متعددة. |
| Playwright user journeys | Partial | `tests/e2e/spec_journeys.spec.ts`, `playwright.config.ts`, CI | `npx playwright test` فقط مع المتصفحات والـ stack | ملف الرحلات موجود ومهيأ؛ في هذه المهمة لم أشغّل رحلة حية، ووجود job `e2e` لا يثبت أنها نفذت على هذا الرأس. |
| جودة Python (`scripts/check.sh`) | Complete | `scripts/check.sh`, `pyproject.toml` | `bash scripts/check.sh` | ruff check/format، mypy، وpytest لمجموعات محددة كما في النص الفعلي للسكربت. لا يغطي TypeScript أو E2E. |
| خط CI | Complete | `.github/workflows/ci.yml`, `tests/ci/` | `node tests/ci/check-ci-workflow.mjs` (42 فحصًا)، `node tests/ci/check-a11y-snapshots.mjs` (29 فحصًا)؛ CI runs checks on PR | jobs: `validate`, `typecheck`, `check`, `run_qa_checks`, `e2e`, `a11y`, `containers`. `AATM-de3c75f2` أضاف `a11y`: تشغيل `npm run test:a11y` (axe + RTL/LTR) في Chromium ورفع `a11y-rtl-screenshots`، وأزال تشغيل هذه الحزمة من `e2e` كي يُفشل العيب مهمة باسمه. E2E يكتشف وجود الشرائح وقد يتخطى التشغيل إن غابت. لا أضع نتيجة CI عن بعد قبل أن تتوفر. |
| توزيع/نشر production، حاويات وTLS/secret manager | Not started | `docs/DEPLOYMENT.md`; لا compose/Dockerfile | — | لا يوجد نشر production أو Docker/Compose في الشجرة؛ تشغيل uvicorn/Vite المذكور للتطوير فقط. |
| فريق برمجي كامل (manager → workers → draft PR → human merge) | Not started | — | — | هدف في مواصفة المنتج، ولا يوجد orchestrator دورة فريق متكاملة في الشجرة الحالية. |
| OpenAPI export مُلتزم، Desktop/Electron، MCP، schedules/knowledge | Not started | `docs/SPEC.md` (الأهداف) | — | FastAPI يقدم مخططه وقت التشغيل، لكن لا يوجد تصدير وثائقي OpenAPI مُلتزم أو تلك الشرائح التنفيذية. |

## 2. حالة وثائق هذه المهمة و§11

| Document | Status | Implementation path | Verification / Tests | Notes |
|---|---|---|---|---|
| Installation instructions | Complete | `docs/INSTALL.md` | `tests/ci/check-required-docs.mjs` | أوامر محلية وإعداد آمن بلا قيم أسرار. |
| Development guide | Complete | `docs/DEVELOPMENT.md` | `tests/ci/check-required-docs.mjs` | يطابق البوابات ومسارات المستودع. |
| Development session log | Complete | `docs/DEVELOPMENT_LOG.md` | مراجعة محتوى ومدقق الوثائق | يسجل البيئة والاختبارات الحقيقية وحدود الفحص. |
| Implementation status | Complete | `docs/IMPLEMENTATION_STATUS.md` | مدقق الوثائق | يفرّق بين أجزاء التنفيذ وحالة المنتج، ويتضمن المسارات والاختبارات والقيود. |
| UI guide | Complete | `docs/UI_GUIDE.md` | مدقق الوثائق + اختبارات الواجهة المسجلة | يشرح الموجود ويعلن غياب screenshots المحفوظة. |
| Deployment guide | Complete | `docs/DEPLOYMENT.md` | مدقق الوثائق | يحدد أن النشر الفعلي غير مهيأ بدل اختراع حاويات. |
| Security review | Complete | `docs/security/REVIEW.md` | مدقق الوثائق | مراجعة مكتبية محدودة؛ ليست pentest أو اعتمادًا أمنيًا. |
| Security policy/threat model | Complete | `docs/security/SECURITY.md` | مدقق الوثائق | حدود/إجراءات وأعمال باقية وفق SPEC §3.2. |
| وثائق §11 الأخرى (قرارات/إعادة استخدام/اعتماديات/تصميم/بروتوكول/Adapters/OpenAPI) | Not started | `docs/TECHNICAL_DECISIONS.md`, `docs/SOURCE_CODE_REUSE_AUDIT.md`, `docs/DEPENDENCY_AUDIT.md`, `docs/SYSTEM_DESIGN.md`, `docs/PROTOCOL.md`, `docs/ADAPTERS.md`, OpenAPI artifact | — | هذه المهمة لا تنشئها؛ تبقى مطلوبة في مسار لاحق ولا تعني أن المتطلبات الوثائقية كلها اكتملت. |

## 3. فروق وثائق الحالة الموروثة

`docs/RUNBOOK.md` و`docs/DELIVERY.md` يحويان snapshot أقدم يصف backend على أنه غير موجود ويسجل نتائج/أرقام CI تاريخية. شجرة هذا الرأس تحتوي `backend/app/main.py` وشرائح أخرى. أضيفت إحالة تحريرية أعلى الوثيقتين إلى هذا الجرد الحالي؛ تبقى جداول snapshot فيهما تاريخية إلى أن تُراجع بالكامل. لا تستخدم أرقام الاختبارات التاريخية كتقرير عن هذا الرأس.

## 4. أولويات العمل التالية

1. تشغيل وقياس CI على رأس PR المخصص لهذا التوثيق وتسجيل الحالة الناتجة.
2. تحديث RUNBOOK/DELIVERY كاملًا بعد اعتماد snapshot حالي، بما في ذلك تصحيح تفاصيل التشغيل والاختبارات القديمة.
3. إكمال مشغل Browser Bridge/WebSocket وuserscript end-to-end مع mock provider، مع اختبار Origin/credential/verification/secret redaction.
4. إضافة نشر موثق (TLS، secrets، persistence، migrations/rollback، health checks) ثم اختباره؛ لا تنشر الإعدادات المحلية الحالية كما هي.
5. مراجعة أثر `a11y-rtl-screenshots` من أول تشغيل لمهمة CI `a11y` على رأس الـ PR، وتحديث أي لقطة صراحةً بـ `npm run screenshots` إن كان الانحراف تصميميًا؛ ثم تصدير OpenAPI ملتزم يغلق آخر صف `Not started` في `docs/SPEC.md §11`. (فحص PostgreSQL أُضيف في `AATM-bdc75989` عبر `tests/test_postgres_parity.py`؛ يبقى ما هو خارج نطاقه: نشر إنتاج فعلي على PostgreSQL، ونسخ احتياطي/استعادة مُجرَّبان.)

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
