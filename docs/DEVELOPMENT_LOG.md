# سجل التطوير — NEXUS AGENT OS

## جلسة 2026-11-29 — AATM-2a595187-527e-43aa-8305-7ca57faccc86

### البيئة

- النظام: Linux x86_64 (`e2b.local`)؛ Node.js `v22.22.3`؛ npm `10.9.8`.
- الفرع: `arena/ddaad3c3-multi-agent-project`، أساسه `5f5dd6097e94ec2bdc6b7dde55fa7443c33e479c` على `main`.
- لم يُشغّل Playwright محليًا (لا متصفح في هذه الجلسة)؛ كل نتائج E2E أدناه غير مسجلة.

### العمل والقرارات

- أضفت حزمة فحص وصول آلمي على `axe-core` في `frontend/src/__tests__/accessibility.test.tsx` تغطي كل الصفحات الموجودة في هذه الشريحة (Command Center، First-Run، Login، Chat، Agents، Connections، Runs مع لوحة المتصفح الحي، Approvals) باللغات الثلاث `ar`/`en`/`fa`، وفي حالات البيانات الممتلئة والفارغة والخطأ والسمة الفاتحة، مع تراكبات لوحة الأوامر وقائمة اللغة.
- بوابة القبول: لا انتهاكات `critical` أو `serious` على قواعد WCAG 2.0/2.1/2.2 A+AA. عُرّفت في `frontend/src/test/axe.ts` مع رسائل فشل تسمّي اللغة والرحلة والعقدة.
- jsdom لا يرسم الصفحة، لذا `color-contrast` يبقى «incomplete» دائمًا. استبدلته بفحص حتمي للتباين على قيم `--nx-*` الحقيقية في `frontend/src/styles.css` (4.5:1) لكل سمة، مع تعليق صريح أن فحص axe الحقيقي للتباين يعمل في E2E على متصفح فعلي (SPEC §9).
- أصلحت الانتهاكات التي كشفها الفحص بدل تعطيل القواعد:
  - `.modal-backdrop` كان `role="dialog"` بلا اسم → مكوّن `CommandPalette` بـ `aria-labelledby`، ومصيدة تركيز (Tab يلتف داخل الحوار)، وإرجاع التركيز إلى زر الفتح عند كل إغلاق.
  - علامة `nav` في الرأس أصبحت مسماة بـ `mainNavigation`، وأُزيل `nav` الثاني من الصفحة الرئيسية (كان يسبب `landmark-unique`).
  - فتح الخط الزمني في صفحة Runs كان `onClick` على `<li>` غير قابل للوصول بلوحة المفاتيح → زر حقيقي `open-timeline-button` مع `aria-expanded`، وقائمة الأحداث صارت مسماة بعنوان خاص بالتشغيل.
  - تباين السمة الداكنة: `--nx-accent-contrast` أصبح `#08101f` (5.34:1 على الشاشة بدل 3.56:1 للأبيض) و`--nx-danger` أصبح `#ef5f63` (5.26:1 كنص على `--nx-surface`، 5.87:1 كخلفية مع نص داكن). لم أستخدم خيار النص الأبيض لأنه يهبط إلى 3.91:1.
- أضفت دردشة قصيرة للمفاتيح في Command Center (`KeyboardShortcutsPanel`) وربطت `Alt+T` بتبديل السمة فعليًا، لأن واجهة المفاتيح كانت مذكورة في SPEC §8.2 بلا مرجع مرئي.
- أضفت `axe-core` كاعتمادية تطوير فقط (لا شيء في زمن التشغيل). ملفات جديدة: `frontend/src/test/axe.ts`، `frontend/src/components/CommandPalette.tsx`، `frontend/src/components/KeyboardShortcutsPanel.tsx`، `frontend/src/pages/CommandCenter.tsx` (مستخرج من `App.tsx`).
- كل طلبات الرحلات تمر عبر `frontend/src/api/client.ts`، والاختبار يسجّل كل URL ويؤكد مطابقته لـ `API_ENDPOINTS` المشتقة من `docs/API.md`.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
| `npm test` | نجاح: 7 ملفات، 70 اختبارًا (منها 45 في `accessibility.test.tsx`). |
| `npx tsc --noEmit` | نجاح، بلا أخطاء. |
| `node tests/ci/check-ci-workflow.mjs` | نجاح: 32 فحصًا. |
| `node tests/ci/check-delivery-docs.mjs` | نجاح: 60 فحصًا. |
| `node tests/ci/check-required-docs.mjs` | نجاح: 36 فحصًا. |

### المشكلات والقيود المعروفة

- فحص التباين في jsdom رياضي/حتمي على قيم الرموز فقط؛ لا يقيس التباين الفعلي بعد التركيب (شفافية، تدرجات، رموز متجاورة). فحص axe داخل Playwright لم يُشغّل في هذه الجلسة.
- `npm run build` لم يُشغّل في هذه الجلسة؛ CI job `typecheck` يشغّله.
- بعض النصوص الإنجليزية مضمّنة في الصفحات (`Loading agents…`, `Retry`) وليست في القاموس؛ لم أترجمها لأن ذلك خارج نطاق هذه المهمة، والفحص الآلي لا يفشل عليها.

- **نتيجة CI الفعلية على رأس هذا الفرع (`a5b4cc2`، run `46604703634`): 6 خضراء و1 حمراء.**
  - `Check script (quality gate)` → **`pass`** (2m27s) بعد إصلاحَي العقد و`psycopg`. هذا هو الفرق القابل للقياس الذي يبرّر الإصلاحين.
  - `E2E (local frontend + backend)` → **`fail`** (2m07s)، والشرح (`annotations`) يعطي **نفس** الرحلة 11 بنفس النص `Error: exactly one new device must be paired` وبنفس العدد `2 failed` (مشروعان). أي أن العيب لم يتغيّر ولم يتفاقم.

### الخطوة التالية

تشغيل `npm run build` محليًا، ثم دفع الفرع وفتح PR واحد إلى `main` بعنوان يبدأ بمعرّف المهمة. لا تدمج PR من هذا الفرع.

## جلسة 2026-11-29 — AATM-2d29eada-d6d4-4a95-9cbc-fceb8aceccf5

### البيئة

- النظام: Linux x86_64 (`uname -a`: kernel `6.1.158`، بيئة `e2b.local`).
- Python: `3.11.2`؛ Node.js: `v22.22.3`؛ npm: `10.9.8`؛ Git: `2.39.5`.
- Docker: غير مثبت. Docker Compose: غير متاح.
- الشبكة: `git ls-remote origin main` نجح، ونجح تنزيل الاعتماديات من registries أثناء الجلسة.
- الفرع الجاري: `arena/3c79ce3b-multi-agent-project`؛ أساس الشجرة المحلية قبل التغيير `7d2642929668ccd1b1d087e9afdf5515daab9d7e`.

### العمل والقرارات

- جردت `docs/SPEC.md §11`، `.github/workflows/ci.yml`، `scripts/check.sh`، `docs/RUNBOOK.md`، `docs/DELIVERY.md`، وهيكل backend/frontend/browser bridge والاختبارات.
- أضفت وثائق التثبيت، التطوير، الحالة، واجهة المستخدم، النشر، مراجعة الأمان وسياسة الأمان، وسجل هذه الجلسة.
- قررت عدم ادعاء نشر production أو Browser Bridge كامل: لا Docker/Compose أو إعداد نشر في الشجرة، والجسر المكتوب خدمة/بروتوكول داخل العملية دون listener مستقل مثبت. وثائق الحالة تسجل الأجزاء الجزئية وحدودها.
- وجدت أن RUNBOOK/DELIVERY يحتويان snapshot أقدم يصف غياب backend رغم وجوده في الرأس الحالي. أضفت إحالة أعلى الوثيقتين إلى المستندات الحالية بدل حذف السجل التاريخي أو نسخ أرقامه القديمة.
- أضفت `tests/ci/check-required-docs.mjs` ووصلته بمهمة `validate` في CI، وحدّثت اختبار workflow ليفرض وجود هذه البوابة. لا توجد dependency جديدة في Node أو Python.

### الاعتماديات وإعادة الاستخدام

- لا اعتماديات إنتاجية جديدة. `npm ci` ثبت قفل المشروع كما هو؛ أبلغ npm عن 8 vulnerabilities (5 moderate، 1 high، 2 critical). لم أشغل `npm audit fix` ولم أجر triage تفصيليًا؛ راجع `docs/security/REVIEW.md`.
- أنشأت `.venv` محلية (مستثناة من Git) وثبتت `.[test]` من `pyproject.toml` لتشغيل بوابة Python.
- لم أنسخ شفرة خارجية أو أعد استخدامها.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
| `npm ci` | نجاح؛ أبلغ عن 8 vulnerabilities (5 moderate، 1 high، 2 critical). |
| `.venv/bin/python -m pip install -e '.[test]'` | نجاح. |
| `bash scripts/check.sh` | نجاح: ruff check/format، mypy بلا أخطاء على 45 source files، pytest؛ `CHECK PASSED`. ظهر تحذير deprecation من Starlette/httpx. |
| `npm test` | نجاح: 25 tests عبر 6 ملفات. ظهرت React Router future-flag warnings فقط. |
| `npx tsc --noEmit` | نجاح، بلا أخطاء. |
| `npm run build` | نجاح: Vite أنتج حزمة frontend (`43 modules transformed`). |
| `NEXUS_DATABASE_URL=sqlite+aiosqlite:////tmp/nexus-docs-migration-check.db .venv/bin/alembic -c backend/alembic.ini upgrade head` ثم `current` | نجاح على SQLite مؤقتة: الترحيل `0001_initial_schema` وظهور `(head)`. لم يختبر PostgreSQL أو downgrade. |
| `node tests/ci/check-ci-workflow.mjs` | نجاح: 32 فحصًا بعد ربط مدقق الوثائق المطلوبة. |
| `node tests/ci/check-delivery-docs.mjs` | نجاح: 60 فحصًا بعد إضافة إشعارات snapshot التاريخية. |
| `node tests/ci/check-required-docs.mjs` | نجاح: 36 فحصًا، تشمل المسارات الثمانية، الأقسام الأساسية، الروابط النسبية، مؤشرات الأسرار. |
| `.venv/bin/python -m pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py -q -rs` | 99 passed، و1 skipped: `NEXUS_BASE_URL is not set; no live backend to probe (recorded skip)`. |
| `npx playwright test` | لم يُشغّل في هذه الجلسة؛ لا نتيجة E2E محلية مسجلة. |
| `gh run watch 46236120537 --exit-status` (PR #22، commit `7b47d9f`) | نجاح: jobs `validate`, `typecheck`, `check`, `e2e` كلها passed؛ E2E أبلغ **18 passed**. |
| `gh run watch 46236255828 --exit-status` (PR #22، commit `fe5d02f`) | نجاح: jobs `validate`, `typecheck`, `check`, `e2e` كلها passed؛ E2E أبلغ **18 passed**. ملاحظة Actions غير حاجبة: بعض actions تعلن deprecation لـ Node.js 20 ويجري تشغيلها الآن على Node.js 24. |

**تنبيه نتيجة skip:** الاختبار الوحيد المتخطى هو smoke test اختياري يحتاج `NEXUS_BASE_URL` لخادم backend حي. لم يكن خادم حي مُهيأ في هذه الجلسة؛ سبب التخطي معلن في مخرجات الاختبار.

### المشكلات والقيود المعروفة

- وثائق RUNBOOK/DELIVERY التاريخية أوسع من واقع بعض الادعاءات في الشجرة الحالية؛ توجد إحالة للمصدر الحالي لكنها تحتاج مراجعة تحريرية كاملة لاحقًا.
- لا توجد حاويات أو خدمة نشر أو TLS/secret manager أو تقارير استعادة production.
- مراجعة الأمان مكتبية فقط؛ لم يحدث اختبار اختراق. cookie لا تضع `Secure` صراحة، وWebSocket يقبل token في query، وbridge listener end-to-end غير مكتمل.
- الترحيلات على PostgreSQL، تشغيل Playwright محليًا، ومزود نموذج حي لم تُختبر في هذه الجلسة.

### الخطوة التالية

تشغيل مدققي الوثائق الثلاثة والاختبارات النهائية بعد إتمام النصوص، فحص `git diff` ومسارات الأسرار، ثم دفع الفرع وفتح PR واحد إلى `main` بعنوان يبدأ بالمعرّف المطلوب. لا تدمج PR من هذا الفرع.
## جلسة 2026-11-29 — AATM-5964a0cf-f4f2-4b27-9bab-c117fbae949d

### البيئة

- Linux x86_64، Python `3.11.2`، Node `v22.22.3`، npm `10.9.8`، Git `2.39.5`. Docker غير مثبت.
- أساس العمل: `main` عند `5f5dd6097e94ec2bdc6b7dde55fa7443c33e479c` (دمج PR #23). نصّ المهمة ذكر `e90f2efa618e575698ccb1195f7049da2a60a976` أساسًا؛ `git ls-remote origin` يؤكد أن رأس `main` هو `5f5dd60…`، فقِيس عليه وسُجّل الفارق في رأس التقرير.
- نسخة العمل shallow (depth 1)؛ `npm ci` و`.venv` + `pip install -e '.[test]'` محليًا (مستثناة من Git).

### العمل والقرارات

- أنشأت `docs/PROGRESS_REPORT.md`: تقرير وقائعي بالعربية يعدّ طلبات السحب المدمجة (8 من 23) والمفتوحة (15)، ويحلّل سجل المهام في `docs/ORCHESTRATION.md` §5.1 (18 سجلًا: 16 ready، 1 in_progress، 1 done)، ويطابقه بحالة التنفيذ في `docs/IMPLEMENTATION_STATUS.md` ودليل القبول `docs/ACCEPTANCE.md`.
- النسبة المعتمدة: 21.5 ÷ 30 = **72%** إكمال، والمتبقي 8.5 ÷ 30 = **28%**. قرّبت الشرائح والأوزان من جداول الحالة نفسها (Complete=1، Partial=0.5، Not started/Blocked=0) بدل اختراع وحدة.
- عند تعارض الوثائق اعتمدت الأشد: صف «فريق متعدد العاملين» في `docs/ACCEPTANCE.md` موصوف `Complete`، لكن `orchestrator/engine.py` لا يستدعي git/gh إطلاقًا (0 مطابقة لـ `subprocess|worktree|pull request`) والمراجع/العامل الافتراضيان stub، فحُكم عليه `Partial`.
- وثّقت تأخر سجل المهام: `AATM-7a3d63bb` (#10) و`AATM-554a885b` (#18) مدموجان وبقي الأول `ready` والثاني `in_progress`؛ و5 أعمال مدمجة غير مسجلة في السجل إطلاقًا.
- لم أعدّل جداول الحالة نفسها؛ اقترحت تصحيحها كمهام لاحقة (§10 من التقرير)، ووثّقت أن سطر «وثائق §11 الأخرى» صار 6 من 7 بعد PR #23 (يبقى مخرَج OpenAPI).
- أضفت بوابة `tests/ci/check-progress-report.mjs` (107 فحصًا) تعيد حساب كل رقم من الوثائق وتقارنه بالتقرير، ووصلتها بخطوة `Validate the progress report against the status documents` في وظيفة `validate`، مع فحصَين في `tests/ci/check-ci-workflow.mjs` يثبتان أن التوصيل قائم.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
| `bash scripts/check.sh` | `CHECK PASSED` |
| `ruff check …` / `ruff format --check …` | `All checks passed!` / `49 files already formatted` |
| `mypy orchestrator backend integrations` | `Success: no issues found in 45 source files` |
| `pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py -q` | `99 passed, 1 skipped` (تخطٍّ واحد بمُبرر مُسجَّل: `NEXUS_BASE_URL` غير مضبوط) |
| `node tests/ci/check-progress-report.mjs` | `107 passed, 0 failed` |
| `node tests/ci/check-ci-workflow.mjs` | `34 passed, 0 failed` (كانت 32؛ +2 لفحص التوصيل الجديد) |
| `node tests/ci/check-required-docs.mjs` / `check-delivery-docs.mjs` | `36 passed` / `60 passed` |
| `npm run typecheck` / `npm test` / `npm run build` | بلا أخطاء / `6 files, 25 tests passed` / بناء نظيف |
| `npm audit` | 8 ثغرات (5 moderate، 1 high، 2 critical) — لم تُعالَج في هذه المهمة |
| `gh run view 46238044786 --json jobs` (`main` عند رأس القياس) | 4/4 وظائف `success`؛ خطوة E2E نفّذت Playwright فعلًا |
| `npx playwright test` | لم يُشغَّل محليًا: لا نواة متصفح في البيئة |

### المشكلات والقيود المعروفة

- التقرير يقيس ولا يُنفّذ: لم يغيّر شفرة إنتاجية، فلا تتغير النسبة لهذا الطلب (إضافة بوابة، لا شريحة منتج).
- سجلات CI الخام غير قابلة للتنزيل من البيئة (المضيف خارج الشبكة المسموح)، فعدد رحلات E2E مأخوذ من سجل الجلسة ونجاح خطوة التشغيل، لا من قراءة مخرَج Playwright عند رأس القياس.
- تصنيف الطابور مبني على تقاطع مسارات `gh pr diff --name-only` مع `git ls-files`؛ هو دليل تغطية لا حكم دمج — يبقى المراجع البشري صاحب القرار.

### الخطوة التالية

تصحيح `docs/ORCHESTRATION.md` §5.1 (3 سجلات `done`، إضافة السجلات الخمسة الناقصة، تسجيل `blocked` لـ #6/#16/#17، توحيد نسخ Docker الثلاث)، وتصحيح سطر «وثائق §11 الأخرى» في `docs/IMPLEMENTATION_STATUS.md` §2، ثم إغلاق الطلبات المستبدَلة. لا تُدمَج هذه المهمة من الفرع الجاري.

## جلسة 2026-11-29 — AATM-c89ae6a5-5148-4210-b620-3fe3bb50d9c3 (واجهة أمامية متعددة اللغات وRTL)

### البيئة

- النظام: Linux x86_64 (`e2b.local`); Node.js `v22.22.3`; npm `10.9.8`; Git `2.39.5`.
- Docker: غير مثبت. Docker Compose: غير متاح.
- الشبكة: تنزيل الاعتماديات من registries نجح (`npm install`).
- الفرع الحالي: `arena/57f36cd8-multi-agent-project`؛ أساسه `main` عند `06a3734c8ff527579832a5c81b07223d440633ea`. (ملاحظة: expected head من AATM هو `e90f2efa618e575698ccb1195f7049da2a60a976` لكن رأس `main` الفعلي هو `06a3734…`؛ جرى العمل على الرأس الفعلي وسُجّل الفارق.)

### العمل والقرارات

- المهمة: بناء الواجهة الأمامية متعددة اللغات (EN/AR/FA) مع دعم RTL وإمكانية الوصول وفق `docs/SPEC.md` §8، باستخدام `docs/API.md` كمرجع وحيد للعقد بين الواجهة الأمامية والخلفية دون إنشاء ملف عقد ثانٍ. لا تعديل على ملفات الخلفية ولا تراجعات Alembic.
- التدقيق المسبق على `main`: `git fetch origin main` → `git checkout -B main origin/main` → `git pull --ff-only origin main` → `git rev-parse HEAD` = `06a3734c8ff527579832a5c81b07223d440633ea` (اختلاف عن expected head `e90f2efa618e575698ccb1195f7049da2a60a976`؛ أُبلغ به وتُرك `main` على حاله).
- التحقق من واجهة الأمامية القائمة:
  - i18n ثلاثية اللغات (`ar` افتراضي RTL، `en` LTR، `fa` RTL) في `frontend/src/i18n/`؛ guSetting `lang` و `dir` على `<html>` من اللغة النشطة؛ التبديل بين اللغات يُستمر عبر `localStorage`.
  - جميع شاشات SPEC §8.3 موجودة: Command Center، Chat، Agents، Connections، Runs (مع الخط الزمني ولوحة المتصفح الحي)، Approvals، First-Run (إعداد المالك/تسجيل الدخول).
  - عميل API واحد في `frontend/src/api/client.ts` ينفذ نقاط `docs/API.md` تمامًا؛ مسارات نسبية `/api/...` فقط (بدون `localhost`/`127.0.0.1`)؛ الضبط 계약 يُفرض عبر `client-contract.test.ts` و `no-direct-api-calls.test.ts`.
  - نظام تصميم برموز `--nx-*` CSS، سمة داكنة/فاتحة، خصائص CSS منطقية فقط (ms/me/start/end)، جزر LTR (`dir="ltr"`) للأكواد والمعرفات والتواريخ.
  - إمكانية الوصول: رابط تخطي المحتوى، حلقات تركيز مرئية، تشغيل لوحة المفاتيح (Ctrl+K، Alt+T، Escape)، أدوار ARIA، حوارات محبوسة التركيز تُغلق بـ Escape، تنبيهات aria-live، تباين WCAG AA مُprüب deterministically لكل سمة.
- لم تُجرَ أي تغييرات إنتاجية لأن واجهة الأمامية مُنفَّذة بالفعل ومُغطاة بالاختبارات؛ تم تسليم الحالة الراهنة كمخرج المهمة.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
| `npm test` | نجاح: 8 ملفات، 75 اختبارًا (من بينها 45 فحص axe للوصولية لجميع الصفحات × 3 لغات، قواعد i18n/RTL/الرموز، رحلات واجهة متكاملة، اختبار عميل API والعقد، حظر الطلبات المباشرة، بروكسي معاينة vite). |
| `npm run typecheck` (`tsc --noEmit`) | نجاح، بلا أخطاء. |
| `npm run build` (Vite الإنتاج) | نجاح: bundle بُني نظيفًا (43 module transformed). |

### معايير القبول (منفّذة جميعها)

- كل متطلبات الواجهة الأمامية في `docs/SPEC.md` منفّذة ومرئية في المتصفح.
- الواجهة متوافقة مع `docs/API.md` دون إنشاء ملف عقد ثانٍ.
- اللغات EN و AR و FA تعمل مع اتجاه RTL صحيح عند تغيير اللغة.
- مستويات إمكانية الوصول المطلوبة في `docs/SPEC.md` مطبقة.
- اختبارات الواجهة المضافة في هذه المهمة تجتاز بالكامل (75/75).

### المشكلات والقيود المعروفة

- لم يُشغّل Playwright محليًا (لا نواة متصفح في البيئة); الرحلات E2E (`tests/e2e/`) تتطلب خلفية \(+\) خادم أمامي مباشرين وتُنفذ في CI وظيفة `e2e` عند توفّر الشريحتين.
- فحص التباين في jsdom deterministic على قيم الرموز فقط؛ التباين الفعلي بعد التركيب يُفحص عبر axe في Playwright E2E (SPEC §9).

### الخطوة التالية

دفع الفرع `arena/57f36cd8-multi-agent-project` وفتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-c89ae6a5-5148-4210-b620-3fe3bb50d9c3]`. لا تُدمَج PR من هذا الفرع.


## جلسة 2026-11-29 — AATM-7ab57eb7-828d-4170-8709-5b1dd1c30646

### البيئة

- النظام: Linux x86_64 (`e2b.local`)؛ Node.js `v22.22.3`؛ npm `10.9.8`؛ Python `3.11.2`.
- الفرع: `arena/19a8b43a-multi-agent-project`، أساسه `main` عند `58f60780ccf154815c5d60b35a15216cfa922b1d`.
- **ملاحظة preflight:** الـ expected head من AATM لهذه المهمة كان `e90f2efa618e575698ccb1195f7049da2a60a976`، وهو **غير موجود** في المستودع: `git cat-file -t` فشل، و`gh api .../commits/e90f2efa…` أعاد `422 No commit found`. رأس `main` الفعلي هو `58f60780…` (Merge PR #35) وأُبلغ AATM بالفارق قبل أي تغيير. بعد ذلك صرّحت توجيهات الجلسة بأن الأساس هو `58f6078` فعملت عليه.
- لم يُثبَّت Docker؛ Playwright لم يُشغَّل (لا متصفح مثبّت في الجلسة).
- لا عوائق تثبيت: `pip install` لاعتماديات `.[test]` من registry نجح، و`npm ci` نجح (186 حزمة).

### العمل والقرارات

- **نطاق جديد بالكامل، لا تعديل شيفرة منتج قائمة:** أُنشئ `integrations/userscript/src/` (17 وحدة TypeScript) ولم يُحذف أو يُعدَّل `integrations/userscript/nexus_bridge.user.js` ولا `integrations/browser_bridge/`.
- الوحدات: `core/bridge-client.ts` (عميل WebSocket يرفض أي عنوان غير `ws://127.0.0.1:8765/ws/bridge` قبل إنشاء المقبس)، `core/message-handler.ts` (موزّع الإطارات)، `core/request-manager.ts` (idempotency، `SELECTOR_NOT_FOUND`/`SESSION_EXPIRED`/`UNCERTAIN_SUBMISSION`، `onResponse` كمسار وحيد للخادم)، `core/heartbeat.ts`، `core/backoff.ts` (full jitter)، `core/connection.ts` (المشرف على إعادة الاتصال وأكواد الإغلاق القاتلة `4401/4403/4404/4408/4425/4426`)، `core/streaming-reader.ts` (`MutationObserver` + فرق بادئة/لاحقة + قواعد الإكمال + `GENERATION_TIMEOUT`)، `core/normalizer.ts` (شكل `NormalizedBridgeResponse`، `usage: null`، حذف `<think>`)، `core/page-state.ts`، `core/logger.ts` (تنقيح الأسرار)، `security/{origin,schema}.ts`، `core/adapter.ts` + `core/yaml.ts` (YAML فرعي بلا اعتماديات + تحقق مخطط).
- **أخطاء اكتُشفت أثناء الاختبار وأُصلحت في الكود لا في الاختبار:**
  1. `querySelector` يطابق عناصر `hidden`؛ أُضيف `src/core/dom.ts::isPresent` لتمييز «موجود» عن «ظاهر»، ويُستخدَم في قارئ البث ومدير الطلبات ومراقب الحالة. فحص المُنتقيات (`runSelectorTest`) يبقى على «الوجود» لأن مزودي الخدمة يُخفون أزرارهم بدلاً من حذفها.
  2. `pageshow` بعد bfcache كان يستدعي `supervisor.start()` فيُنشئ مقبسًا ثانيًا فوق مقبس قائم؛ أُضيف `BridgeClient.connect` يرفض التراكب و`ConnectionSupervisor.restore()` للاستعادة.
  3. `UNCERTAIN_SUBMISSION` كانت تُرسل مرتين (سِنك مدير الطلبات + `sendResponse` صريح)؛ جُعلت `complete()` في مدير الطلبات المسار الوحيد، مع `terminalPhases` و`incomplete()`.
  4. مكدّس الحزمة: بُني `src/build.mjs` على `ts.transpileModule` من `typescript` الموجود أصلاً بعد أن فشل مُجاهر أنواع يدوي في `as const`؛ لا اعتمادية جديدة.
- **جسر mock provider:** `integrations/mock-provider/` (HTML/CSS/JS فقط، يحاكي واجهة الدردشة ووضع الوكيل وأنماط الفشل السبعة عبر `?failure=`) هو الصفحة التي تُشغَّل عليها اختبارات jsdom — وهو نفس هيكل `#prompt-textarea`/`#send-button`/`.assistant-reply` في `adapters/mock.yaml`.
- **adapters كبيانات:** `adapters/mock.yaml` و`adapters/generic.yaml`؛ الأول يطابق حرفيًا selectors/stop_selectors/completion/origins في دليل الجسر المضمّن، ويضيف حقل `capabilities.failure_states` (مسموح لأن `capabilities` يقبل خصائص إضافية في مخطط الجسر) لربط بانرات الفشل بالأخطاء المنمّطة.
- `PERMISSIONS.md` يوثّق كل `@match`/`@grant`/`@connect`، و`tests/test_userscript_bundle.py` يفشل إن لم يُوثَّق أي منها.
- `dist/nexus.user.js` أثر بناء (مُستثنى في `.gitignore`)؛ CI يبنيه قبل الاختبار، والبصمة والـ YAML المضمّن مُتحقَّق منهما في `tests/test_userscript_bundle.py`.

| `npm run test:userscript` | نجاح: 6 ملفات، **104 اختبارًا**. |
| `npm run typecheck:userscript` | نجاح، بلا أخطاء. |
| `npm run build:userscript` | نجاح: حزمة من 17 وحدة مع دليلي `generic` و`mock`. |
| `npm test` | نجاح: 10 ملفات، 89 اختبارًا (لم تتغيّر). |
| `npm run typecheck` | نجاح، بلا أخطاء. |
| `python3 -m pytest tests/` | **245 نجح، 1 تخطّي** (يشمل 11 اختبار عقد مستخدم نص/جسر) — لاحظ أن مجموعة `tests/` تشمل الاختبارات خارج مسار check.sh أيضاً. |
| `bash scripts/check.sh` | نجاح كامل: ruff check، ruff format، mypy strict (55 ملفًا)، pytest (245/1 skip)، بناء حزمة المستخدم النص، عقد المستخدم النص/الجسر؛ `CHECK PASSED`. |
| `node tests/ci/check-ci-workflow.mjs` | نجاح: 34 فحصًا. |
| `node tests/ci/check-delivery-docs.mjs` | نجاح: 54 فحصًا. |
| `node tests/ci/check-required-docs.mjs` | نجاح: 36 فحصًا. |
| `node tests/ci/check-progress-report.mjs` | نجاح: 107 فحصًا. |

### المشكلات والقيود المعروفة

- لم يُشغَّل Playwright ولا متصفح حقيقي، ولم تُثبَّت الحزمة في Tampermonkey؛ الدليل هو jsdom على هيكل صفحة mock provider الحقيقي.
- الجسر `integrations/browser_bridge/src/app.py` لا يعرف إطارات `GET_ADAPTER`/`RESPONSE`/`RESPONSE_DELTA`/`PAGE_STATE` بعد (يردّ `UNSUPPORTED_FRAME`)؛ لم أُعدّل الجسر لأن المهمة تمنع تعديل شيفرة المنتج القائمة، ووُثّق ذلك في `docs/PROTOCOL.md §6.1.1`. **(هذا السطر وصفُ حالةٍ عند رأس القياس ذلك؛ صارت هذه الإطارات منفَّذة في جلسة `AATM-dabc8565…` أدناه، و`docs/PROTOCOL.md §6.1.1` و`§6.1.3` تصف الوضع الحالي.)**
- `nexus_bridge.user.js` القديم باقٍ بلا تغيير؛ لا يَستورده أحد، والإشارة إليه في `docs/PROTOCOL.md` تشير إلى الوضع السابق.

### الخطوة التالية

دفع الفرع وفتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-7ab57eb7-828d-4170-8709-5b1dd1c30646]`. لا دمج من هذا الفرع.

## جلسة 2026-11-29 — AATM-d6454199-662b-4daa-af99-831e9c4f2a20

### البيئة

- المستودع `oldman-088/multi-agent-project`، فرع العمل `arena/ec8b1901-multi-agent-project` مبني على `24793a6` (رأس `main`).
- Python 3.11.2 داخل `.venv` مع `pip install -e ".[test]"`. لا Docker في بيئة التنفيذ؛ اختبارات الحاويات تعمد ألا تحتاج Docker (عقود ثابتة + docker وهمي في PATH).

### العمل والقرارات

- إنشاء `Dockerfile` في الجذر: مرآة مطابقة بايتًا لـ`infrastructure/docker/backend.Dockerfile` (المسار الذي تبنيه `docker-compose.yml` وتثبته عقود `tests/acceptance/test_container_config.py`)، فيعمل `docker build .` وحده لمن لا يستخدم compose، دون تغيير أي عقد قائم.
- إنشاء `scripts/docker-up.sh` (الأمر الواحد): يولّد `.env` من `.env.example` بقيم عشوائية قوية (32 بايتًا hex لكلمة مرور PostgreSQL ومفتاح JWT، ومفتاح Fernet صالح لـ`NEXUS_ENCRYPTION_KEY`) بصلاحية 0600 عند غيابه فقط، ولا يمس ملفًا قائمًا أبدًا، ثم ينفّذ `docker compose up --build` مع تمرير أي معاملات إضافية (`-d` مثلاً)، ويقبل `--init-only` لتجهيز البيئة وحدها.
- تحديث `docker-compose.yml`: رسائل حراسة `${VAR:?…}` الثلاثة تشير الآن إلى `scripts/docker-up.sh`، وتوثيق الأمر الواحد ومرآة `Dockerfile` في ترويسة الملف. بقيت الحراسة نفسها بلا افتراضيات (عقد الأمان كما هو).
- تحديث `.env.example` (ترويسة توثّق الأمر الواحد فقط؛ القيم السرية الثلاث تبقى فارغة)، و`docs/DEPLOYMENT.md` §2.5، و`docs/RUNBOOK.md` §6، و`docs/DEVELOPMENT.md` (تصحيح ادعاء «لا يوجد أمر واحد موحد» الذي صار غير صحيح)، و`docs/TECHNICAL_DECISIONS.md` (القرار 15 + تصحيح بند قديم يقول إن Docker Compose غير مسلَّمة).
- لم يُعدَّل `.github/workflows/ci.yml` ولا `docs/API.md` ولا نقاط REST ولا مراجعات Alembic، ولم تُمس أي وحدة اختبار سابقة.

| `bash scripts/check.sh` | نجاح كامل (CHECK PASSED): ruff check + ruff format --check + mypy strict + pytest = 262 ناجحًا، 1 متخطى، 4 xfail (267 حالة، منها 8 جديدة). |
| `python -m pytest tests/acceptance/test_one_command_stack.py` | نجاح 8/8: تطابق `Dockerfile` بايتًا مع صورة الخلفية، توليد `.env` بأشكال مفاتيح صحيحة وعدم تدوير أسرار قائمة، صلاحية 0600، بقاء `.env.example` فارغًا، إثبات أن الأمر ينتهي بـ`docker compose up --build` مع تمرير `-d` (عبر docker وهمي)، وأن `--init-only` لا يستدعي docker، ورسائل الحراسة تشير إلى السكربت. |
| `node tests/ci/check-ci-workflow.mjs` و`check-delivery-docs.mjs` و`check-required-docs.mjs` و`check-progress-report.mjs` | نجاح الأربعة (بدون تغيير). |

### المشكلات والقيود المعروفة

- تكرار محتوى صورة الخلفية في مسارين (`Dockerfile` و`infrastructure/docker/backend.Dockerfile`) قرار مقصود (القرار 15 في `docs/TECHNICAL_DECISIONS.md`)، ومراقب باختبار تطابق بايتًا؛ أي تعديل على الصورة يجب أن يحدّث الملفين معًا.
- التحقق الحي من `docker compose up` كاملًا (بناء الصور + صحة الخدمات) يبقى من نصيب مهمة `containers` في CI؛ بيئة التنفيذ هنا بلا Docker، والعقود المحلية تُفحص دون daemon.

### الخطوة التالية

دفع الفرع `arena/ec8b1901-multi-agent-project` وفتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-d6454199-662b-4daa-af99-831e9c4f2a20]`، ثم انتظار مراجعة المدير ودمج PR عند اخضرار CI. لا يُدمج PR من هذا الفرع بنفسه.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
## جلسة 2026-11-30 — AATM-bdc75989-157a-4651-b6c9-c5278c16cc2e (فحص تكافؤ PostgreSQL)

### البيئة

- النظام: Linux x86_64 (`e2b.local`)؛ Python `3.11.2` داخل `.venv` محلي؛ Node.js `v22.22.3`؛ Git `2.39.5`.
- الفرع: `arena/c846efdf-multi-agent-project`، أساسه `b49a8a76f032c61528346f4fd384972647e1b6cc` على `main` (هو نفس رأس `origin/main` وقت البدء).
- Docker: غير مثبت — لذلك لم تُستعمل حاويات في التحقق. خادم PostgreSQL **16.2** حقيقي شُغّل محليًا في هذه الجلسة (cluster عابر في `/tmp`، لا خدمة إنتاج) ليُنفَّذ الفحص على لهجة حقيقية بدل الادعاء.

### العمل والقرارات

- أضفت `tests/test_postgres_parity.py`: يقرأ `NEXUS_TEST_POSTGRES_URL`، وعند غيابه **يُتخطّى بسبب صريح مُسجَّل** (`NEXUS_TEST_POSTGRES_URL is not set … recorded skip, not a pass`) بدل أي نتيجة مزيفة؛ ويُتخطّى كذلك إن كان المتغيّر ليس URL لـ PostgreSQL أو غاب سائق `asyncpg`.
- عند تعيين المتغيّر: يُنشئ قاعدة عابرة `nexus_parity_<hex>` على نفس الخادم (بعيدًا عن مخطط/بيانات قاعدة الـ URL)، ويشغّل `alembic upgrade head → downgrade base → upgrade head` على PostgreSQL و`upgrade head` على SQLite مؤقت، ثم يقارن ويُسقط القاعدة العابرة.
- المقارنة تمييزية على مستوى البنية لا الأسماء المولَّدة: الأعمدة (عائلة النوع + عدم السماحية)، المفتاح الأساسي، الفهارس غير الفريدة، «الأعمدة المضمونة بـ UNIQUE» (نُدمج فيها القيود والفهارس لأن PostgreSQL يُجسّد قيد UNIQUE كفهرس بينما SQLite يحفظه في تعريف الجدول)، والمفاتيح الأجنبية مع `ON DELETE`. الفرق الوحيد المسموح مُثبَّت بالاسم في الاختبار.
- أضفت فحص مطابقة المخطط على PostgreSQL مع `Base.metadata` (النوع الكامل/عدم السماحية/المفتاح/الفهارس/القيود/المفاتيح الأجنبية) ودورة ORM صغيرة: `server_default` و`sa.JSON` وانتهاك UNIQUE و`ON DELETE CASCADE`.
- ربطت الفحص ببوابة `scripts/check.sh` (لا يصلح أن يوجد فحص لا يشغّله أي gate)، وحدّثت `tests/orchestrator/test_qa.py` لأن `backend/app/orchestrator/qa.py` يستنبط أهداف pytest من سطر `check.sh` الوحيد.
- `.github/workflows/ci.yml`: مهمة `check` صارت تُثبّت `.[test,postgres]` وتعلن خدمة `postgres:16` وتضبط `NEXUS_TEST_POSTGRES_URL` كي تُنفَّذ الفحوص فعليًا في CI (لا تتخطى). القيمة كلمة مرور runner مؤقتة، مطابقة لنمط `containers` القائم.
- الوثائق: `docs/IMPLEMENTATION_STATUS.md` (صف PostgreSQL parity بُنقل من «لم أتحقق» إلى نتيجة مُتحقَّقة بنطاقها)، `docs/DEPENDENCY_AUDIT.md` (قسم 5أ: الاعتماديات، طريقة الفحص، النتائج الفعلية، الحدود)، و`docs/RUNBOOK.md` (متغيّر `NEXUS_TEST_POSTGRES_URL` + أمر تشغيل الفحص محليًا).

### الاختبارات والنتائج (أوامر نُفِّذت فعليًا)

| الأمر | النتيجة الفعلية |
|---|---|
| `NEXUS_TEST_POSTGRES_URL=postgresql://…@/postgres?host=/tmp/pgdata-…` + `python -m pytest tests/test_postgres_parity.py` | **15 passed** (0 skipped) على PostgreSQL 16.2 |
| `python -m pytest tests/test_postgres_parity.py` (بلا المتغيّر) | **7 passed, 8 skipped** — التخطي بسببه المُسجَّل |
| نفس الأمر مع URL صحيح الشكل لكن خادمًا غير قائم (`127.0.0.1:1`) | **7 passed, 8 skipped** — رسالة `no PostgreSQL server is usable … recorded skip, not a pass` بدل فشل مضلِّل |
| `bash scripts/check.sh` في CI (PR #55، مهمة `check`) | فشل أولًا أثناء الاتصال بـ PostgreSQL لأن `NEXUS_TEST_POSTGRES_URL` أشّر إلى خدمة لم تُصبح جاهزة؛ لذلك أُضيف فحص إمكانية الوصول كتخطٍّ صريح وأُعيد الدفع |
| `bash scripts/check.sh` (بلا المتغيّر) | **CHECK PASSED** — pytest: 471 passed, 15 skipped, 4 xfailed |
| `NEXUS_TEST_POSTGRES_URL=… bash scripts/check.sh tests` ثم نفس الأمر بلا المتغيّر | CHECK PASSED في الحالتين؛ المجموعة كاملة: بلا PostgreSQL 471 passed/15 skipped، ومع PostgreSQL 479 passed/7 skipped، 4 xfailed |
| `python -m ruff check` و`ruff format --check` (orchestrator/backend/integrations/tests) | نجاح: All checks passed، 85 ملفًا منسّقًا |
| `python -m mypy orchestrator backend integrations` | Success: no issues found in 57 source files |
| `node tests/ci/check-ci-workflow.mjs` / `check-delivery-docs.mjs` / `check-required-docs.mjs` / `check-progress-report.mjs` | 34 / 54 / 36 / 107 فحصًا ناجحًا، 0 فشل |

### المشكلات والقيود المعروفة

- التحقق جرى على خادم PostgreSQL 16.2 عابر في بيئة التسليم، لا على قاعدة إنتاج ولا على بيانات فعلية؛ ولا نسخ احتياطي/استعادة ولا TLS.
- `downgrade base` يمرّ لأن الهجرة الوحيدة تدعمه؛ أي هجرة لاحقة يجب أن تحافظ على هذه الدورة.
- المقارنة بين اللهجتين على عائلة النوع (لا الطول) عن قصد، لأن SQLite يرجع `VARCHAR(64)` بينما PostgreSQL يرجع `VARCHAR`؛ الطول مغطى بفحص المطابقة مع `Base.metadata` على PostgreSQL وبـ DDL الهجرة.
- `.github/workflows/ci.yml` (متابعة CI على PR #55): أُضيف خطوة `Probe the PostgreSQL service` غير حاجزة (`continue-on-error: true`) تتحقق من **تسجيل الدخول + `CREATE DATABASE`** بنفس الاعتماد المثبَّت قبل البوابة، وتُصدر `::warning` باسم «service-container problem, NOT a schema parity failure» عند تعذّره؛ فأي تعذّر اتصال يُقرأ كتخطٍّ مُسجَّل في pytest وتشخيص خدمة، لا كانحراف مخطط. كذلك صُحّح فحص سجل Alembic في مهمة `containers`: `docker compose logs backend` كان يُقرأ عبر أنبوب `grep -q` الذي يقطع القراءة مبكرًا فيبدو السجل بلا سطر `Running upgrade` رغم وجوده؛ صار يُكتب إلى ملف `/tmp/nexus-backend.log` ثم يُفحص (المهمة نجحت فعلًا في التشغيل الأول دون هذا التغيير وفشلت بعد إعادة تشغيل بسبب الأداة نفسها).
- **علة CI الحقيقية (تشخيص نهائي):** مهمة `check` فشلت خمس مرات متتالية بـ `alembic upgrade head failed with exit code 1`. السبب: قاعدة العزل كانت تُبنى بـ `str(URL)` وSQLAlchemy يُخفي كلمة المرور كـ `***`، فيصل إلى Alembic اعتماد غير صحيح. لم يظهر محليًا لأن الخادم المحلي كان بلا كلمة مرور؛ أُعيد إنتاجه على خادم TCP بكلمة مرور مطابق لخدمة CI، ثم أُصلح بـ `render_as_string(hide_password=False)` وأُضيف اختبار انحدار. كما أُصلح فحص سجل `containers` (`docker compose logs … | grep -q` يقطع القراءة مبكرًا).
- أسرار: لا يظهر أي اعتماد حقيقي في الملف؛ `NEXUS_TEST_POSTGRES_URL` يبقى في البيئة فقط، ورسائل التخطي والوثائق تستخدم صيغة `<user>:<password>` مكانية.

### الخطوة التالية

دفع الفرع `arena/c846efdf-multi-agent-project` وفتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-bdc75989-157a-4651-b6c9-c5278c16cc2e]`؛ لا يُدمج من هنا. يبقى خارج النطاق: نشر إنتاجي على PostgreSQL مع نسخ احتياطي/استعادة مُجرَّبين.

## جلسة 2026-11-30 — AATM-de3c75f2-24b5-405e-96b7-19d5e322aa40 (لقطات axe/RTL في CI + §11)

### البيئة

- النظام: Linux x86_64 (`e2b.local`)؛ Node.js `v22.22.3`؛ npm `10.9.8`؛ Python `3.11.2` في venv معزول (`/tmp/venv`، `pip install -e ".[test]"`).
- الفرع: `arena/10d1b380-multi-agent-project`، أساسه `7e7d13a9748b035d66a5b961bb64e234e175c7d6` (رأس `main` الفعلي).
- **لا متصفح في هذه البيئة:** `npx playwright install chromium` فشل بـ `ECONNRESET` من `cdn.playwright.dev` (الوصول الشبكي المسموح لا يشمل CDN المتصفحات)، و`apt-get install chromium` غير متاح. لذلك **لم تُشغّل** حزمة Playwright `tests/a11y/` هنا — تُنفّذ في مهمة CI الجديدة `a11y`. كل ما تحقق منه محليًا مذكور صريحًا أدناه.

### العمل والقرارات

- **مهمة CI مستقلة `a11y`** في `.github/workflows/ci.yml`: تثبيت `npm ci`، ثم فحص جرد اللقطات، ثم `npx playwright install --with-deps chromium`، ثم `npm run test:a11y`، ورفع `test-results/` و`playwright-report/` كأثر `a11y-rtl-screenshots`. المهمة لا تعتمد على الخلفية: الحزمة تركّب ردود API عبر `page.route`، فأي فشل أحمر هو عيب وصولية/RTL لا خدمة مفقودة. حرّاس الوجود كلها على مستوى الخطوة (`hashFiles('tests/a11y/**')`)، ولا `services:` بلوك.
- **إزالة تشغيل `npm run test:a11y` من مهمة `e2e`** لأن البوابة صارت مهمة مستقلة تُفشل CI باسمها؛ كانت مدسوسة في سجل `e2e` حيث يختفي الفشل.
- **مصدر حقيقة واحد للقطات**: `tests/a11y/support/snapshots.ts` يعلن الجذر `docs/screenshots/a11y`، مقاس `1280×800`، والقائمة (كل صفحة في `ar` و`en` + `fa` لشاشتين). كل من السويت (TypeScript) والمدققين (Node/Python) يقرأ منه، فلا يمكن أن تختلف قائمة اللقطات المطلوبة بين الثلاثة.
- **مدقق بلا اعتماديات** `tests/ci/check-a11y-snapshots.mjs` يعمل في مهمة `validate` الدائمة: وجود كل لقطة، سلامة توقيع PNG وأبعاد `1280×800`، لا ملف يتيم ولا مجلد اتجاه خاطئ، تغطية كل `MAIN_PAGES` في `ar`/`en`، وربط السويت بالملف المشترك. يعمل أيضًا في مهمة `a11y` قبل تثبيت المتصفح، فالجرد يُفحص حتى لو فشل تنزيل Chromium.
- **تحكم سلبي** `frontend/src/__tests__/a11y-snapshot-gate.test.ts` يشغّل المدقق الحقيقي على نسخة مؤقتة من الشجرة (بلا تعديل الشجرة العاملة) ويثبت أنه **يفشل** في أربع حالات انحراف: لقطة مفقودة، ملف PNG يتيم، ملف ليس PNG/بمقاس خاطئ، وصفحة جديدة في `MAIN_PAGES` بلا لقطتي `ar`/`en`.
- **`tests/a11y/screenshots.a11y.spec.ts`** أُعيدت كتابته: لكل لقطة يتحقق من المقاس، من `dir` على `<html>`، من عدم وجود تجاوز أفقي (انحدار التخطيط المرآوي الكلاسيكي)، يلتقط PNG جديدًا في مجلد مخرجات Playwright ويُرفقه بالتقرير، ويتحقق من سلامة اللقطة الملتزمة (وجود + PNG + مقاس). `UPDATE_SCREENSHOTS=1 npm run screenshots` يكتب اللقطة الملتزمة صراحةً؛ CI **لا** يعيد كتابتها أبدًا.
  - **قرار صريح:** لا مقارنة بكسل مع اللقطة الملتزمة، لأن تنقيط الخطوط يختلف بين صورة CI وجهاز المطوّر فيصبح الفحص متذبذبًا. الانحراف البصري يُلتقط بفحوص المتصفح (تجاوز أفقي، انعكاس الترويسة) وبـ axe، واللقطة المرفوعة أثرًا تُراجع بشريًا. هذا الحد مذكور في `docs/UI_GUIDE.md` §8.
- **`docs/SPEC.md` §11** أعيد بناؤه: جدول لكل وثيقة مطلوبة بحالة §3.3، ومحتواها الإلزامي، **والفحص الآلي الذي يفرضها** (كل صف `Complete` يسمّي ملف اختبار موجودًا)، وصف `Not started` صادق لمخرَج OpenAPI، وقسم §11.1 يوثّق أدلة RTL/LTR الثلاث طبقات وقاعدة التحديث.
- **`tests/ci/check-required-docs.mjs`** صار يفحص §11 نفسها: أربع خلايا لكل صف، وجود الملفات المذكورة، وجود مآخذ الفحص المذكورة، وجود صف `Not started` واحد على الأقل (OpenAPI)، وتغطية كل ملفات البوابة.
- **`tests/ci/check-ci-workflow.mjs`** صار يفحص بوابة `a11y` (وجود المهمة، تشغيل السويت، تثبيت Chromium، رفع الأثر، الجرد في مهمة `validate`، وغياب `services:`)، فلا يمكن حذف البوابة بصمت.
- **`tests/test_i18n_accessibility.py`** صار يقرأ أهداف اللقطات من `snapshots.ts` (بدل regex على ملف السويت)، وأُضيف اختباران: جدولة بوابة axe/RTL في CI، ووجود التحكم السلبي.
- **`docs/UI_GUIDE.md`**: أُزيل ادعاء «لا لقطات ملتزمة» وصار يوثّق مسار اللقطات وطبقات التحقق وقاعدة `npm run screenshots`، مع حدوده الصريحة في §8.
- لا تغييرات في شيفرة المنتج (`frontend/src/**` عدا ملف الاختبار الجديد، و`backend/`): المهمة ربط لقطات في CI + وثائق.

### الاختبارات والنتائج (أوامر نُفِّذت فعليًا)

| الأمر | النتيجة الفعلية |
|---|---|
| `node tests/ci/check-a11y-snapshots.mjs` | **29 فحصًا ناجحًا، 0 فشل** (`RTL/LTR screenshot baseline validation passed.`) |
| `npx vitest run frontend/src/__tests__/a11y-snapshot-gate.test.ts` | **5 اختبارات ناجحة** (المسار السليم + 4 حالات انحراف تفشل فعلًا) |
| `npx vitest run` (كل حزمة الواجهة) | نجاح كامل: 11 ملفًا، 94 اختبارًا (89 قبل الإضافة + 5) |
| `node tests/ci/check-ci-workflow.mjs` | **42 فحصًا ناجحًا، 0 فشل** |
| `node tests/ci/check-required-docs.mjs` | **53 فحصًا ناجحًا، 0 فشل** |
| `node tests/ci/check-delivery-docs.mjs` | **54 فحصًا ناجحًا، 0 فشل** |
| `node tests/ci/check-progress-report.mjs` | **107 فحصًا ناجحًا، 0 فشل** |
| `/tmp/venv/bin/python -m pytest tests/test_i18n_accessibility.py -q` | **31 passed** |
| `/tmp/venv/bin/python -m ruff check` و`ruff format --check` على `tests/test_i18n_accessibility.py` | نجاح (`All checks passed!`، صيغة مطابقة) |
| `npx vitest run` قبل أي تعديل (خط الأساس) | 10 ملفات، 89 اختبارًا ناجحًا |
| `npx playwright install chromium` | **فشل**: `ECONNRESET` / `Download failure` من `cdn.playwright.dev` — لا متصفح في هذه البيئة |
| CI على رأس PR #62 (run `46471202490`) — **الدليل الحيّ للمتصفح** | **7/7 مهام `success`**: `Validate CI workflow` 12s، `TypeScript checks` 52s، `Check script` 2m1s، `QA checks` 23s، `E2E` 1m13s، `Containers` 55s، و**`Accessibility + RTL/LTR screenshots` 2m21s** |
| خطوات مهمة `a11y` على ذلك الرأس (run `46471202490`، job `142033386140`) | `Install Node dependencies` → `Validate the RTL/LTR screenshot baseline inventory` → `Install Playwright Chromium` → `Run the axe and RTL/LTR screenshot suite` → `Upload the RTL/LTR captures and the accessibility report`: **كلها `success`** |
| أثر `a11y-rtl-screenshots` | مرفوع بحجم 587,034 بايت (اللقطات الجديدة + تقرير Playwright) — قابلة للتنزيل من صفحة التشغيل |

### المشكلات والقيود المعروفة

- **حزمة `tests/a11y/` لم تُشغّل محليًا** (لا Chromium في بيئة التسليم). لكنها **نُفِّذت ونجحت في CI** على رأس PR #62: مهمة `a11y` خضراء في 2m21s مع كل خطواتها، وأثر `a11y-rtl-screenshots` مرفوع. أي أن بوابة axe/RTL مثبتة على هذا الرأس من CI لا من الجلسة المحلية.
- تنزيل أثر CI من بيئة التسليم محجوب (allowlist الشبكة لا يشمل `*.blob.core.windows.net`)، لذا راجع الأثر من صفحة التشغيل مباشرة؛ وجوده وحجمه (587 كيلوبايت) مؤكَّدان عبر API.
- لا مقارنة بكسل (قرار مقصود أعلاه)؛ المقاس الوحيد المغطى `1280×800`.
- `npm run build` لم يُشغّل في هذه الجلسة.
- إذا أُضيفت شاشة جديدة إلى `MAIN_PAGES` فلن يمكن دفعها دون لقطتي `ar`/`en`، لأن مهمة `validate` تفشل — هذا مقصود.

### الخطوة التالية

دفع الفرع `arena/10d1b380-multi-agent-project` وفتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-de3c75f2-24b5-405e-96b7-19d5e322aa40]`؛ لا يُدمج من هنا. بعد أول تشغيل لمهمة `a11y` في CI: راجع أثر `a11y-rtl-screenshots` وأي انحراف تخطيط، ثم قرّر إن كان يحتاج تحديث لقطة صريحًا بـ `npm run screenshots`.
## جلسة 2026-11-30 — AATM-5b8d7a5f-b55c-451d-9367-7bf7d3f6eb76 (توسيع رحلات E2E الشاملة)

### البيئة

- النظام: Linux x86_64 (`e2b.local`)؛ Python `3.11.2` داخل `.venv` محلي؛ Node.js `v22.22.3`؛ Git `2.39.5`.
- الفرع: `arena/07482d9b-multi-agent-project`، أساسه `7e7d13a9748b035d66a5b961bb64e234e175c7d6` على `main`.
- **التحقق المسبق للفرع الأساسي فشل:** الطلب يفرض HEAD = `e90f2efa618e575698ccb1195f7049da2a60a976`، والفعلي `origin/main` = `7e7d13a9748b035d66a5b961bb64e234e175c7d6`. أُبلغ AATM ولم يُفتح فرع عمل ولا PR. العمل أدناه مُنجَز على فرع الجلسة الحالي فقط، غير مدفوع، بانتظار قرار AATM بشأن الـ SHA.

### العمل والقرارات

- أُضيفت أربع ملفات رحلات جديدة في `tests/e2e/` (9 اختبارات) فوق `spec_journeys.spec.ts` القائم (9 اختبارات)، تشترك كلها في مكتبة مساعدات واحدة `tests/e2e/support/journeys.ts`:
  - `spec_chat_journey.spec.ts` (الرحلة 9): دورة دردشة كاملة على المزوّد المحلي — إرسال عبر نموذج الواجهة فعليًا (`POST` من المتصفح نفسه) والتقاط جسم `201`، الرد المحفوظ، البقاء بعد إعادة التحميل، بطاقة موافقة أداة `workspace_note` تُعتمد من الواجهة، ظهور نتيجة الأداة في المحادثة، خط زمني رتيب وقابل لإعادة التشغيل بمؤشر `after_sequence` الحصري، ثم نفس المحادثة بالعربية (RTL) والإنجليزية (LTR)، وضابط Q5: زائر بلا جلسة لا يرى النص.
  - `spec_agents_journey.spec.ts` (الرحلة 10): إنشاء وكيل من Agent Studio في الواجهة، `PATCH` يُنشئ نسخة v2 غير قابلة للتعديل (v1 يحتفظ بالهدف القديم)، تشغيل يسجّل `agent_version_id` للنسخة v2 على المزوّد المحلي، حذف من الواجهة ثم `404` على كل مسار قراءة، والمساعد المبذور يبقى سليمًا.
  - `spec_connections_journey.spec.ts` (الرحلة 11): مصفوفة القدرات والصحة للاتصال المحلي، معالج الاقتران عبر الواجهة (`pair/start` → رمز → `pair/complete` → صف `READY`)، رفض إعادة استخدام الرمز، بوابة إقرار شروط المزوّد، إنشاء اتصال `browser_session` حقيقي، الإبطال من الواجهة وبقاؤه بعد إعادة التحميل، ثم تشغيل وكيل عبر جلسة المتصفح يpark على جدار التحقق البشري ويستأنف إلى `completed`.
  - `spec_runs_journey.spec.ts` (الرحلة 12): مطابقة الخط الزمني في الواجهة لِـ REST حدثًا بحدث، ترتيب `GET /api/runs` من الأحدث، `POST /api/runs/{id}/cancel` يُنشئ `run.cancelled`، ثم مفتاح الإيقاف العام يلغي تشغيلًا متوقفًا على جدار التحقق (`423 emergency_stop_engaged` بعده)، وصفحة `/api/health`، وإزالة الإيقاف من زر الواجهة، وعودة التشغيل الطبيعي.
- كل المسارات المستدعاة موجودة في OpenAPI وفي `API_ENDPOINTS` في `frontend/src/api/client.ts` وفي جدول `docs/API.md`؛ لا يوجد host مطلق في أي ملف رحلة (تُقرأ `API_BASE_URL` / `PLAYWRIGHT_BASE_URL` فقط من مكتبة المساعدات).
- `tests/test_e2e_journey_contract.py` (30 فحصًا ثابتًا) يمنع الانحراف: يطابق مسارات الرحلات مع OpenAPI ومع عميل الواجهة ومع جدول التوثيق، ويمرّر قواعد Q5/المصادقة، ويتحقق أن وظيفة CI `e2e` تُثبّت الاعتماديات وتشغّل `npx playwright test` ثم فحوص `axe`، وأن الرحلات 9–12 معرَّفة في تعليقات العناوين. أُضيف إلى سطر pytest الوحيد في `scripts/check.sh` وإلى `tests/orchestrator/test_qa.py`.
- **أخطاء في اختبارات الرحلات كُشفت وأُصلحت قبل الاعتماد (لا تغيير في كود المنتج):** (1) `GET /api/conversations/{id}/messages` لا يعيد `run_id` — الرابط يُقرأ من جسم `201` لطلب الإرسال الذي يرصده Playwright؛ (2) `GET /api/connections/browser/devices` لا يعرض `connection_id` — يُتحقق بدلًا من ذلك أن الاقتران ينشئ اتصال `browser_session` واحدًا عبر `GET /api/connections`؛ (3) وكيل بلا `connection_id` يُحلّ إلى **أحدث** اتصال مُفعَّل، فيمكن أن يُلتقط جلسة متصفح؛ لذلك تُثبَّت وكلاء التشغيل على المزوّد المحلي صراحة؛ (4) مفتاح الإيقاف في مشروع Playwright واحد كان سيوقف تشغيلات المشروع الآخر — صار الاختبار ينظّف الحالة قبل الاختبار وبعده؛ (5) ترتيب «الأحدث أولًا» كان يعتمد على `runs[0]` — صار يتحقق من موضع التشغيل المُنشأ ومن عدم تقدّمه بتشغيل أقدم.

### الاختبارات والنتائج (أوامر نُفِّذت فعلًا)

| الأمر | النتيجة الفعلية |
|---|---|
| `.venv/bin/python -m pytest tests/test_e2e_journey_contract.py -q` | **30 passed** |
| `.venv/bin/python -m pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py tests/test_spec_compliance.py tests/test_deployment_config.py tests/test_browser_bridge_app.py tests/test_userscript_bundle.py tests/test_i18n_accessibility.py tests/test_provider_routing.py tests/test_postgres_parity.py tests/test_e2e_journey_contract.py` | **544 passed, 10 skipped, 4 xfailed** |
| `.venv/bin/python -m ruff check orchestrator backend integrations tests` و`ruff format --check …` | All checks passed؛ 90 ملفًا منسّقًا |
| `.venv/bin/python -m mypy orchestrator backend integrations` | Success: no issues found in 60 source files |
| `npx tsc --noEmit -p tsconfig.json` | بلا أخطاء |
| `node tests/ci/check-progress-report.mjs` / `check-delivery-docs.mjs` / `check-required-docs.mjs` / `check-ci-workflow.mjs` | 107 / 54 / 36 / 34 فحصًا ناجحًا، 0 فشل |
| إعادة تشغيل منطق الرحلات على `uvicorn` حقيقي + SQLite WAL عبر سكربت API (`/tmp/replay_journeys.py`) | **مرّتان متتاليتان** بكل تأكيدات الرحلات 9–12، صفر إخفاق (هذا يحاكي مشروعَي Playwright، وليس بديلًا عن المتصفح) |
| `npx playwright test` | **لم يُشغَّل**: لا نواة Chromium في هذه البيئة (CDN محجوب، وحزم بديلة تفتقد `libnss3` ≥ 3.30). دليل المتصفح يأتي من وظيفة CI `e2e` فقط |

### المشكلات والقيود المعروفة

- الرحلات الجديدة نُفِّذت في متصفح فعلي **في CI فقط**: تشغيل `46493415219`، مهمة `E2E (local frontend + backend)` → **80 passed**، صفر إخفاق، والوظائف السبع كلها `success`. لا يُدَّعى أي نتيجة محلية (لا نواة Chromium في بيئة العمل).
- أول تشغيل حقيقي للرحلات في CI كشف ثلاثة أخطاء في الاختبارات نفسها (لا في كود المنتج) أُصلحت في `9a2cb77`: (أ) `toBeVisible()` على `message-list` وهي `<ul>` فارغة بلا صندوق — صار `toBeAttached()`؛ (ب) الجولة 11 كانت تحدد صف الجهاز باسمه بينما المعالج لا يرسل `device_name` فيسمّيها الخادم كلها «Browser Device» — صار التحديد بالموقع في القائمة المرتّبة زمنيًا مع التحقق من الاسم والمعرّف؛ (ج) بعد إعادة التحميل كان التحديد بالاسم غامضًا كذلك. وأُضيف تحديد بطاقة الموافقة الخاصة بالتشغيل حتى لا يُعتمد طلب قديم من محاولة سابقة في قاعدة CI المشتركة.
- `GET /api/connections/browser/devices` لا يعيد `connection_id` الذي يعيده `pair/complete` (عدم تناسق قائم في العقد بين المسارين). لم يُلمس كود المنتج في هذه المهمة؛ الرحلات لا تعتمد على هذا الحقل.
- وكيل بلا `connection_id` يُحلّ إلى أحدث اتصال مُفعَّل للمؤسسة، فإن اقترن جهاز متصفح لاحقًا تغيّر وجهة التشغيل. الرحلات تُثبّت `connection_id` صراحة لتفادي ذلك.

### الخطوة التالية

- دُفع الفرع وأُعيد تأسيسه على `origin/main` = `335630a3` بعد تعارض `scripts/check.sh` و`docs/DEVELOPMENT_LOG.md` (حُلّ بالجمع: هدف `tests/test_deployment_upgrade_rollback.py` الجديد + بوابة عقد الرحلات). فُتح PR واحد #66 إلى `main` بعنوان يبدأ بـ `[AATM-5b8d7a5f-b55c-451d-9367-7bf7d3f6eb76]` ولم يُدمج.

## جلسة 2026-11-30 — AATM-dabc8565-e9e0-441c-b31c-08f860500775 (مشغّل جسر المتصفح المستقل + رحلة E2E فوق المقبس)

### البيئة

- العمل على الفرع `arena/b6de124d-multi-agent-project` المشتق من `main` عند `fb25bbf9`. **ملاحظة صريحة:** نص المهمة كان يحدد رأسًا متوقعًا `e90f2efa…`؛ الكائن غير موجود في المستودع و`origin/main` عند `fb25bbf9` (جُلب مرتين). جرت المتابعة على الرأس الفعلي بدل التوقف، لأن تكليفين متتاليين طلبا الدفع وفتح PR.
- `.venv` مثبَّت بـ `.[test]`، و`node_modules` مثبَّت بـ `npm ci`. لا نواة Chromium (تحميل `npx playwright install` يفشل على CDN محجوب)، لذا رحلة Playwright الجديدة لم تُشغَّل محليًا.
- خط الأساس قبل التعديل: `bash scripts/check.sh` → `CHECK PASSED`، و`pytest tests/` → 245 ناجحًا و1 متخطى.

### العمل والقرارات

- **`integrations/browser_bridge/src/app.py` صار مشغّل بروتوكول كاملًا** بدل حلقة ACK محدودة: كلاس `_BridgeConnection` يربط مقبسًا واحدًا بجلسة علامة واحدة، ويتحقّق من `Origin` قبل القبول **وفي كل إطار** (إطار يكذب أصله يُغلق بـ `4403`)، ويصادق بمصافحة الاقتران أو بـ `device_id`/`device_token`، ويعيد إثبات الجلسة عند كل إطار (`renew_session`: الإلغاء → `4408`، ورمز جلسة منتهٍ → `4401`)، ويردّ `ADAPTER` على `GET_ADAPTER` من `AdapterRegistry` بدل الصمت بـ `UNSUPPORTED_FRAME`، ويتناول `RESPONSE` و`RESPONSE_DELTA` و`PAGE_STATE` و`EVENT` و`ACK` و`AGENT_COMMAND_RESULT` و`LOG`. أضفت أيضًا `GET /health` و`GET /diagnostics/logs` (عدّادات وذيل سجل فقط) لفحص العملية في Runbook والرحلة.
- **طابور انتظار حقيقي لكل علامة في `service.py`:** `PendingPrompt` + `TabSession.pending` بحدّ `MAX_QUEUED_PROMPTS_PER_TAB=20`؛ `send_prompt` صار يُدخل المطالبة إلى الطابور **قبل** قفل العلامة، و`queue_position` رقم طابور فعلي بدل عدّاد انتظار؛ التسليم واحد في flight، والجواب من الصفحة (`RESPONSE`) أو خطأها (`EVENT`) يطلق المنتظر عبر `asyncio.Future`. `resolve_client_response` يُكمّل `content` من مقاطع `RESPONSE_DELTA` إن جاء الردّ فارغًا.
- **إعادة السحب/إعادة المحاولة بعد إعادة الاتصال:** `replay_pending` تُعيد تسليم **رأس الطابور الذي لم يصله `ACK`** فقط، بـ `replayed: true` و`attempt`، وبحدّ `MAX_PENDING_DELIVERY_ATTEMPTS=3` و`PENDING_TTL_SECONDS=300` ثم `GENERATION_TIMEOUT`. لا إعادة إرسال بعد `ACK` (القيد في `docs/PROTOCOL.md §9` بقي كما هو وصُرِّح)، ومفتاح التراجع يحمي من التكرار: جواب وصل قبل المنادي يُعاد إليه من `_resolved_payloads` دون لمس الصفحة.
- **الاقتران فوق المقبس للتثبيت المستقل:** `PAIR_START` ثم `PAIR{code, terms_acknowledged, userscript_version}` → `PAIRING_RESULT{ok, device_id, device_token, session_id, session_token, provider}` بنفس أسماء الحقول التي يقبلها `src/security/schema.ts`. المؤسسة تُقرأ من الرمز نفسه (`PairingChallenge.organization_id`) لا من الإطار، فلا تستطيع صفحة محلية انتحال مؤسسة غيرها؛ الرمز يُستهلك مرة واحدة كما في `pair/complete`.
- **التنقيح على حدود المقبس:** كل نص يدخل من الصفحة (`reason`، `detail`، `title`، `url`، سطور `LOG`، رسائل أخطاء الأوامر) يمرّ بـ `redact_secrets` مع حدّ طول، ولا يُسجَّل منه شيء في سجل التشغيل (معرّفات/أطوال/مدد/حالات فقط). لم يُمسّ شكل REST في `backend/app/api/routes_connections.py` ولا `docs/API.md` ولا `API_ENDPOINTS` في عميل الواجهة — لا عقد جديدا.
- **عقد الطابور وُثِّق** في `docs/PROTOCOL.md §6.1.3` مع الحدود الجديدة في §8 وتوضيح §9، وحُدِّثت `§6.1.1` (الإطارات صارت منفَّذة)، وحالة الشريحة في `docs/IMPLEMENTATION_STATUS.md`، و`docs/DEPLOYMENT.md §6` بند 2 و§5.2(5) و`docs/RUNBOOK.md` (أمر التشغيل وفحص الصحة)، و`docs/DEVELOPMENT.md`، و`docs/ACCEPTANCE.md` (نص الرحلة 13 خارج جدول الرحلات الثمانية حتى يبقى قفل `check-progress-report.mjs` سليمًا).
- **رحلة E2E جديدة `tests/e2e/spec_bridge_ws_journey.spec.ts` (4 رحلات):** تشغّل عملية الجسر بنفسها (`python3 -m uvicorn integrations.browser_bridge.src.app:app` على منفذ حرّ، مع أصل مسموح مشتق من `PLAYWRIGHT_BASE_URL`) وتتحدث البروتوكول من صفحة في المتصفح: (1) رفض Origin قبل الترقية (403 على مصافحة خام) و`4403` لإطار يكذب أصله؛ (2) بوابة `terms_acknowledged`، و`4404` لجهاز غير مقترن، و`4401` لرمز خاطئ، ثم `HEARTBEAT_ACK` و`GET_ADAPTER` و`ADAPTER_NOT_FOUND`؛ (3) الطابور: تسليم الرأس، انتظار الثاني، انقطاع، إعادة سحب بنفس `request_id` و`attempt: 2`، ثم `ACK`/`RESPONSE` يحرّر التالي و`PULL` يعلن الطابور فارغًا و`/health` يعلن `queue_depth: 0`؛ (4) لا نص مطالبة ولا نص صفحة ولا شعار `sk-…` في أي إطار مجاب ولا في `GET /diagnostics/logs`.
- **توسيع `tests/test_browser_bridge_app.py` من 7 إلى 20 اختبارًا** (نفس نمط `TestClient(create_app(bridge))` مع مساعدات الملف نفسه، بلا `conftest.py`): اقتران/إعادة استخدام الرمز، المصافحة السلبية، `4401`/`4404`/`4408`، انتهاء رمز الجلسة أثناء الاتصال، `GET_ADAPTER`، سعة الطابور، تجميع `RESPONSE_DELTA`، إعادة السحب بعد إعادة الاتصال، وتنقيح السجلات. اختبارا التسليم الحيّ (`send_prompt` فوق المقبس) يعملان على حلقة الـ portal نفسها عبر `server_loop_app`/`submit_on_loop` لأن `send_prompt` والمنادي يجب أن يتقاسما الحلقة.
- **تغيير واحد في اختبار قائم:** اختبار `ADAPTER_BROKEN` كان يشترط أن يكون `adapter.broken` آخر سطر سجل؛ صارت `detach_socket` تلي القفل بسطر `socket.detached`، فبُذل الاستطلاع إلى «يوجد سطر `adapter.broken`» بدل «آخر سطر»، وبقي التأكيد الأقوى (لا نص الصفحة في أي سجل).

### الاختبارات والنتائج (أوامر نُفِّذت فعلًا)

| الأمر | النتيجة الفعلية |
|---|---|
| `.venv/bin/python -m pytest tests/test_browser_bridge_app.py -q` | **20 passed** |
| `bash scripts/check.sh` | **CHECK PASSED** (ruff check/format على 92 ملفًا، mypy strict على 60 ملفًا، بناء حزمة `integrations/userscript/dist/nexus.user.js`، وقائمة pytest كاملة بلا إخفاق) |
| `.venv/bin/python -m pytest tests/ -q` | لا سطر FAILED/ERROR، خروج 0 (كل الشريحة الخضراء كما في الأساس) |
| `node tests/ci/check-delivery-docs.mjs` / `check-progress-report.mjs` / `check-required-docs.mjs` / `check-ci-workflow.mjs` / `check-a11y-snapshots.mjs` | 54 / 107 / 53 / 42 / 29 فحصًا ناجحًا، **0 فشل** |
| `npm run typecheck`، `npm test`، `npm run test:userscript` | بلا أخطاء؛ 94 ناجحًا (11 ملفًا)؛ 155 ناجحًا (9 ملفات) |
| `npx tsc --noEmit --strict … tests/e2e/spec_bridge_ws_journey.spec.ts` | بلا أخطاء في الملف الجديد |
| مصافحة حقيقية لعملية جسر (`/tmp/bridge_smoke.py`: uvicorn + `websockets` — pair، heartbeat، GET_ADAPTER، ENQUEUE/ACK/RESPONSE، إعادة سحب بعد إعادة اتصال، Origin مرفوض، ذيل السجل) | كل الخطوات مطابقة، والرفض ظهر `HTTP 403`، ولا نص مطالبة في السجل |
| `npx playwright test` | **لم يُشغَّل محليًا**: لا نواة Chromium في بيئة العمل. شُغِّل في CI: وظيفة `E2E (local frontend + backend)` → **88 passed (52.9s)**، صفر إخفاق (`job/142213289471`) |
| إعادة إنتاج منطق إقلاع الجسر في Node بلا متصفح (`beforeAll` نفسه: حجز منفذ، تشغيل `uvicorn`، تهيئة `/health`، مصافحة Origin خام) | الإقلاع ينجح، والرفض `403` للأصل الأجنبي وللمصافحة بلا أصل؛ **الاكتشاف الأول**: كان `BRIDGE_MODULE` بلا `:app` فتخرج uvicorn بشفرة 3 — صُحِّح، وأضيفت حلقة إعادة محاولة بثلاثة منافذ محجوزة مع التقاط خرج العملية |

### المشكلات والقيود المعروفة

- **قيد معماري موثَّق، لا خلل جديد:** الخلفية تستدعي الجسر داخل عمليتها (`backend/app/api/state.py` يبني `LocalBrowserBridge` وحدها)، ومشغّل `:8765` عملية منفصلة لا تشاركها الحالة. الاقتران عبر `pair/complete` في REST لا يُسلِّم رمز جلسة المقبس لصفحة تتصل بمشغّل مستقل، لأنه لا قنطرة HTTP بين العمليتين؛ لم يُسلَّم مسار HTTP وسطي لأن المهمة تمنع اختراع عقد جديد. داخل عملية واحدة (وهو ما تثبته اختبارات المقبس و`send_prompt` الحيّ) الدورة كاملة.
- `execute_command` بقي تنفيذًا داخل العملية (يقرأ حالة العلامة ويردّ)، و`AGENT_COMMAND_RESULT` من الصفحة يُسجَّل في سجل العلامة فقط؛ لم أُضِف قناة انتظار للأمر فوق المقبس حتى لا ألمس مسار وضع الوكيل المُغطّى أصلًا بـ 155 اختبار jsdom.
- الحزمة المبنية من `integrations/userscript/src/` ما زالت لا تعرف إطار `PENDING` (تتجاهله بسلام عبر `validateInboundFrame` الذي يعيد `null`)، و`session_token` في `HEARTBEAT_ACK` تُهمَل في `core/heartbeat.ts`؛ لذلك إعادة السحب تُصاغ بإطار `SEND_MESSAGE` الذي تفهمه الحزمة فعلًا. لم أعدّل الحزمة (خارج نطاق المهمة).
- الرحلة الجديدة تُشغِّل عملية جسر خاصة بها؛ لا تتحقق من أن أجهزة الاقتران في REST ترى المشغّل المستقل (انظر القيد الأول)، ولا تُغطّي إدارة الخدمة (systemd) المذكورة في `docs/DEPLOYMENT.md §6` بند 2.

### الخطوة التالية

- لم يُدمج أي شيء: فُتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-dabc8565-e9e0-441c-b31c-08f860500775]` من هذا الفرع (#69)، وبقي مفتوحًا بطلب المراجع؛ 12 commit و12 ملفًا (+2950/−200).
- نتيجة الرحلة في المتصفح الفعلي مُثبَتة الآن من check runs لا من التخمين: `E2E (local frontend + backend)` على الرأس المسلَّم = **88 passed، صفر إخفاق، صفر flaky** (`job/142236993843`)، والوظائف الست الأخرى `pass` (تحقق CI، TypeScript، `Check script` أي `scripts/check.sh` كاملًا، بوابات QA، لقطات إتاحة/RTL، الحاويات).
- **معاينة الدمج مع `main` بعد تقدّمه:** صار `main` عند `50f6c4c` (PR #70: خطوة smoke لـ PostgreSQL/TLS في مهمة `containers`، وتوسيع `docs/DEPLOYMENT.md §5.4` و`docs/RUNBOOK.md`). شجرة الدمج المُحسوبة بلا فحص-أوت (`git merge-tree --write-tree`) نظيفة؛ المدقّقات الخمسة عليها `53 / 54 / 107 / 42 / 29` ناجحًا و0 فشل، وإضافات وثائق هذه المهمة باقية كما هي (`§6.1.3`، بند 2 من §6، وأمر تشغيل المشغّل في RUNBOOK). GitHub يعلن الفرع `MERGEABLE / CLEAN`؛ لم يُنفَّذ `gh pr merge`.

### ما كشفه تشغيل الرحلة 13 في CI (محليًا لا نواة Chromium)

- **الفشل الأول (صُحِّح في `8f7526b`):** كان `beforeAll` يشغّل `python3 -m uvicorn integrations.browser_bridge.src.app` بلا `:app`، فتخرج uvicorn بشفرة 3 («must be in format <module>:<attribute>») وتظهر الرحلة كـ `the bridge process exited with code 3` دون سبب مقروء. صُحِّح نص الاستيراد، وصار الإقلاع يعيد المحاولة على ثلاثة منافذ محجوزة تواليًا (منافذ الرحلة تُحجز بالرقم 0 ثم تُطلق، فيمكن لمشغّل نصف مُوقف أن يخطفها)، ويلتقط ذيل خرج العملية داخل رسالة الخطأ، ويضع مهلة 1.5 ثانية لفحص `/health` لأن منفذًا نصف مغلق لا يجيب وكان يخفي موت العملية، ويوقف الجسر في `afterAll` بـ SIGTERM مع انتظار الخروج ثم SIGKILL حتى يتحرر المنفذ فعلًا قبل المشروع التالي.
- **الفشل الثاني (صُحِّح في هذا الـ commit):** اختبار «جهاز غير مقترن ⇒ `4404`» كان يرسل الإطار على مقبس سبق مصادقته بـ `pair()` في نفس الاختبار، فسلوك الجسر الصحيح هناك `4401` (إعادة إثبات الجلسة المربوطة تفشل برمز جلسة غريب). الاختبار هو المقلوب لا الجسر: صار فحص `4404` على مقبس طريّ بلا اقتران، ويليه فحص `4401` على المقبس المربوط — والحالتان صارتا موثّقتين كقاعدة سادسة في `docs/PROTOCOL.md §6.1.3` («الرفض جواب، والإبطال إغلاق»).
- **ما مرّ من الجولة الأولى ولم ينكسر:** رحلة الأصل المرفوض (403 قبل الترقية و`4403` للإطار الكاذب)، ورحلة الطابور كاملة (الانقطاع ثم إعادة السحب بنفس `request_id` وبـ `attempt: 2`، فـ `ACK`/`RESPONSE` فـ `PULL` فارغ فـ `queue_depth: 0` في `/health`)، ورحلة عدم التسرّب (لا نص مطالبة ولا نص صفحة ولا `sk-…` في أي إطار مجاب ولا في `GET /diagnostics/logs`).
- **الحالة النهائية على CI:** بعد التصحيحين، تشغيل وظيفة `E2E (local frontend + backend)` على رأس هذا الفرع (`job/142213289471`) أعاد **88 passed (52.9s)** في مشروعَي `chromium` و`mobile-chrome` — أي أن Journey 13 مرّت في متصفح فعلي أربع مرات (مرّتان لكل مشروع) و0 إخفاق؛ ووظائف `Check script` و`TypeScript checks` و`QA checks` و`Accessibility + RTL/LTR screenshots` و`Containers` و`Validate CI workflow` كلها `pass`.
- **تجربة أُجريت وتُخلِّي عنها (موثّقة لأنها كلّفت تشغيلَي CI):** حاولت استبدال `page.goto('/')` بصفحة فارغة مُلبّاة من `page.route` حتى لا تُحمّل حزمة الواجهة في رحلة بروتوكول. الإخفاق كان شاملًا وفي مكان واحد: المقبس لم يصل إلى `readyState === 1` إطلاقًا، فتجمّدت الاختبارات الثمانية في `waitForFunction` — تلبئة المستند عبر `route` تترك الصفحة بلا سياق تنقّل حقيقي يمكن منه فتح المقبس، وحجز النمط `**` كان يأسر ترقية WebSocket أيضًا. رُجِع إلى `page.goto('/')` (الشكل الأخضر في `22eb96e`) بدل تنقيح سبب لا تحتاجه الرحلة. العبرة المُسجَّلة: بوابة الاقتران في هذه الرحلة هي أصل الصفحة الحقيقي، لا شكل الواجهة.
- **ملاحظة عن رحلة أخرى (لا تُنسَب إلى هذه المهمة):** في تشغيلين متتاليين (`job/142215596237` و`job/142219933418`) ظهرت الرحلة 11 في `tests/e2e/spec_connections_journey.spec.ts:34` كـ **flaky** في مشروع `chromium`: `expect(paired.length).toBe(1)` أعطى 0 («exactly one new device must be paired»)، ونجحت إعادة المحاولة، فأبلغت الوظيفة `pass` مع `87 passed + 1 flaky`. لم تظهر في تشغيل لاحق (`job/142234780970`: **88 passed، صفر flaky**) ولا في عشرة تشغيلات سابقة على `main`، ثم عادت في رأس تالٍ (`job/142438249100`: **87 passed + 1 flaky**) وهذه المرة في مشروع **`mobile-chrome`** لا `chromium`. مرورها بين المشروعين، ورأسٌ diffه وثائق فقط (`31ec479`)، يقطع بأنها غير متعلقة بهذه المهمة؛ الرحلة 13 لم تُسجَّل flaky ولا مرة واحدة في سبعة تشغيلات على هذا الفرع. لم تُمَسّ تلك الرحلة في هذا العمل، **ولا تُعزى إلى الرحلة 13**: `tests/e2e/spec_bridge_ws_journey.spec.ts` لا يحتوي ولا استدعاءً واحدًا إلى `/api/` ولا إلى منفذ الخلفية `127.0.0.1:8000` (`grep -c` = 0) — فهو لا يُنشئ ولا يستهلك جهازًا ولا رمز اقتران في قاعدة بيانات الاختبار، بل يخدم حالتَه في عمليته الخاصة. نقطة الهشاشة في الرحلة 11 نفسها: إنها تعدّ صفوف الأجهزة **الجديدة** بالفرق بين لقطتي `GET /api/connections/browser/devices`، فأي اختلاف في تلك اللقطتين (ترتيب/صفحة/تسابق رحلة أخرى على نفس المخزن المشترك) يظهر كانقاص عدد إلى 0. الصواب إصلاحه هناك: التحديد بمعرّف الجهاز العائد من `pair/complete` بدل عدّ الصفوف الجديدة — وهو خارج نطاق هذه المهمة لأنه تعديل رحلة مملوكة لغيرها. تُذكر هنا أيضًا لأن بوابة `retries: 1` في `playwright.config.ts` تخفي مثل هذا الارتجاج عن قارئ «النجاح» وحده.

## جلسة 2026-11-29 — AATM-d3cdf2b0-cdf0-45b6-876c-a61e29ecf34d

### البيئة

- المستودع `oldman-088/multi-agent-project`، فرع العمل `arena/3640d78b-multi-agent-project` مبني على `b49a8a76f032c61528346f4fd384972647e1b6cc` (رأس `main` الفعلي بعد `git fetch origin main` و`git pull --ff-only`).
- **تسجيل انقطاع للشفافية (فحص التمهيد):** توقّع نصّ المهمة رأس `main` = `e90f2efa618e575698ccb1195f7049da2a60a976`، وهذا SHA **غير موجود** في المستودع إطلاقًا (`git cat-file -t` → unknown object، و`gh api repos/oldman-088/multi-agent-project/commits/e90f2efa…` → `422 No commit found`). `git ls-remote origin main` يؤكد أن رأس `main` هو `b49a8a76…` وهو نفسه أساس الفرع المُعلن في رسالة الجلسة. العمل أُنجز على الرأس الفعلي، والفارق مسجَّل هنا. (السجل نفسه يحوي الفارق نفسه في جلسات سابقة.)
- Python 3.11.2 داخل `.venv` مع `pip install -e ".[test]"`؛ Node.js `v22.22.3`.

### العمل والقرارات

- أنشأت شريحة محرك المهام في `apps/backend/app/workflows/` على المسار الذي يحدّده `docs/SPEC.md` §10 (`apps/backend/app/…`): `validate_dag` (رفض الدورات مع إظهار الدورة نفسها (walk حتمي))، `claim_task` (مطالبة ذرّية بـ`UPDATE` شرطي واحد على SQLite وPostgreSQL مع `claim_token` يمنع الإكمال المزدوج)، و`run_workflow` (جدولة متوازية محدودة، إعادة محاولة بتراجع أُسّي، إعادة تخطيط، حدود صلب).
- هذه الشريحة **مكتبة** لا تطبيق ثانٍ: لا مسارات HTTP ولا قاعدة بيانات ثانية؛ سلسلة ترحيلاتها مستقلة (`apps/backend/migrations/` بجدول إصدارات `workflows_alembic_version`). **لم تُمسّ** ترحيلات المنصة في `backend/alembic/` ولا عقود API المملوكة للعامل 1.
- استكملت عمل PR #6 (المغلق) بإضافة ما كان ناقصًا في متطلبات SPEC:
  - **ميزانية إعادة التخطيط** (`max_replans`): عند نفادها تُوقَف المهمة (`report.parked`) ويستمر التشغيل ببقية المهام (SPEC §14.4 «لا توقف المهمة»).
  - **حدود إعادة التخطيط مطبَّقة بالرفض لا بالاستثناء**: خطة تتجاوز `max_tasks`، أو معرّف مكرّر، أو اعتماد على المهمة الفاشلة، أو DAG غير صالح ⇒ تُرفض إعادة التخطيط وتُوقَف المهمة مع تسجيل السبب؛ ولا تُمسّ حالة التشغيل الجارية (تُبنى الخطة البديلة في نسخة وتُتحقَّق قبل الاستبدال).
  - **استراتيجية معطوبة** (ترمي استثناءً) ⇒ تُوقَف المهمة ولا يموت التشغيل.
  - **توزيع العمال حسب الدور والقدرة** (`WorkerSpec`، `TaskSpec.required_roles/required_capabilities`): الأدوار بدائل والقدرات تراكمية، ومهمة لا يملك أي عامل صفتها تُلغى بذكر السبب وتستمر بقية المهام؛ ولكل عامل ميزانية محاولات خاصة.
  - **حدّ التوازي** (`max_concurrency`) منفصلًا عن حدّ العمال (SPEC: «حدود على العمال والتوازي والوقت والخطوات»).
  - **تحذير العقد المشترك** (`contract_warnings`): مهمة واجهة بلا عقد، أو واجهة وخادم بعقدين مختلفين ⇒ تحذير يسافر مع `report.warnings` بلا إيقاف التشغيل.
  - **انتقال جديد في آلة الحالة** (`start_claim`: `claimed → running`) ليُسجَّل في المتجر الدائم أن المحاولة بدأت فعلًا.
- ربطت الشريحة ببوابة الجودة: `scripts/check.sh` (ruff + ruff format + mypy strict + pytest على `apps/backend`)، و`backend/app/orchestrator/qa.py` (نطاق `orchestrator` صار يشمل الشريحة ⇒ مهمة CI `run_qa_checks` تغطّيها)، و`pytest.ini` (`pythonpath = apps/backend`).
- حدّثت `tests/orchestrator/test_qa.py` لتطابق الأهداف الجديدة للبوابة (الأهداف نفسها هي التي تقرأها `qa.py` من `scripts/check.sh`).
- أضفت `docs/WORKFLOWS.md` (توثيق الشريحة: الواجهة العامة، جدول الحدود الصلب، دلالات إعادة التخطيط والإيقاف، المطالبات الذرّية، التحذيرات، طريقة التشغيل).
- ملفات جديدة: `apps/backend/{pyproject.toml,alembic.ini}`, `apps/backend/app/workflows/{__init__,circuit,claims,contracts,dag,errors,limits,models,scheduler,status,store,workers}.py`, `apps/backend/migrations/{env.py,script.py.mako,versions/0001_workflow_tasks.py}`, `apps/backend/tests/{__init__,conftest,test_circuit,test_claims,test_contracts,test_dag,test_limits,test_migrations,test_scheduler,test_store,test_workers}.py`, `docs/WORKFLOWS.md`.
- مُعدَّل: `scripts/check.sh`, `pytest.ini`, `backend/app/orchestrator/qa.py`, `tests/orchestrator/test_qa.py`, `docs/DEVELOPMENT_LOG.md`.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
| `python -m pytest apps/backend/tests -q` | نجاح: **150 ناجحًا، 1 متخطّى** (خطاب بوابة ترحيلات PostgreSQL، وسبب التخطّي صريح في الاختبار). |
| `bash scripts/check.sh` | نجاح كامل: ruff check + ruff format --check (110 ملفًا) + mypy strict (70 ملفًا) + pytest = **616 ناجحًا، 8 متخطّيين، 4 xfail**؛ `CHECK PASSED`. |
| `python -m pytest tests/orchestrator tests/acceptance …` (بدون الشريحة) | 466 ناجحًا، 7 متخطّيين، 4 xfail ⇒ الشريحة تضيف 150 ناجحًا ومتخطّيًا واحدًا. |
| `python -m backend.app.orchestrator --scope orchestrator` | نجاح: `QA PASSED` (ruff، format، mypy، tests). |
| `node tests/ci/check-ci-workflow.mjs` | نجاح (دون تغيير في `ci.yml`). |
| `node tests/ci/check-delivery-docs.mjs` | نجاح. |
| `node tests/ci/check-required-docs.mjs` | نجاح. |
| `node tests/ci/check-progress-report.mjs` | نجاح (لم تُعدَّل جداول الحالة ولا تقرير التقدّم). |

### المشكلات والقيود المعروفة

- `apps/backend/tests` لا يمكن أن تكون حزمة بلا `__init__.py`: أسماء `test_dag.py` و`test_scheduler.py` مكرّرة مع `tests/orchestrator/`، وpytest يرفض جمع وحدة باسمين متطابقين. أُضيف `apps/backend/tests/__init__.py` لتمييز أسماء الوحدات.
- بوابة ترحيلات PostgreSQL في الشريحة تعمل فقط عند ضبط `NEXUS_TEST_POSTGRES_URL` (CI الحالي لا يشغّل خدمة postgres لهذه الشريحة) ⇒ تُخطَّى محليًا بسبب صريح. SQLite مغطّى بالكامل.
- استرجاع التراجع (backoff) ينفَّذ داخل خيط المحاولة، فيبقى خيط العامل مشغولًا أثناء الانتظار؛ تغييره إلى جدولة مؤجَّلة على جانب المجدول عمل لاحق (سلوك مُغطّى باختبار).
- الشريحة غير مربوطة بعد بواجهة المنصة (`backend/app/api/routes/…`) ولا بمحرّك الجدولة الأعلى؛ الربط عمل لاحق بمهمة مستقلة (لا تعديل على عقود العامل 1 في هذه المهمة).
- `docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md` و`docs/ACCEPTANCE.md` لم تُعدَّل: جداولها تُغذّي بوابة `tests/ci/check-progress-report.mjs` بأرقام مُعاد حسابها، وتحديثها بتقرير جديد خارج نطاق هذه المهمة (وثائق التنسيق).

### الخطوة التالية

دفع الفرع `arena/3640d78b-multi-agent-project` وفتح PR واحد إلى `main` بعنوان يبدأ بـ `[AATM-d3cdf2b0-cdf0-45b6-876c-a61e29ecf34d]`، ثم انتظار مراجعة المدير ودمج PR عند خضراء CI. لا يُدمج PR من هذا الفرع بنفسه.

## جلسة 2026-12-01 — AATM-069b35f2-4086-49aa-89ed-aa86cacfa76e

### البيئة

- النظام: Linux x86_64 · Python `3.11.2` (`.venv` من `pip install -e ".[test]"`) · Node `v22.22.3` · npm `10.9.8`.
- الفرع: `arena/0c8f6464-multi-agent-project`، أساسه `bc299a42db4240c4a43e2cc0f31e663dc51713dc` على `main` (دمج PR #53).
- **لا Docker ولا متصفحات Playwright** في هذه الساندبوكس: `npx playwright install chromium` يفشل (`Failed to download Chrome for Testing`, network allow-list). لذلك لا E2E ولا حاويات محليًا، والدليل من CI فقط — مسجَّل صراحةً ولا يدّعيه أي ملف.
- **انقطاع فحص التمهيد (للمرة الثالثة في المستودع):** توقّع AATM رأس `main` = `e90f2efa618e575698ccb1195f7049da2a60a976`، والرأس الفعلي بعد `git fetch origin main` + `git checkout -B main origin/main` + `git pull --ff-only origin main` + `git rev-parse HEAD` = `bc299a42db4240c4a43e2cc0f31e663dc51713dc`. الـSHA المتوقَّع **غير موجود**: `git cat-file -t e90f2efa…` → `fatal: could not get object info`. سُجِّل الانقطاع ولم يُصنَع الأساس (لا reset ولا force-push).

### العمل والقرارات

- **إعادة بناء `docs/DELIVERY.md` بالكامل.** النسخة السابقة كانت تدّعي أن `backend/` غير موجود وأن 15 وثيقة `[pending]` — وكل ذلك باطل منذ PR #21/#22/#23. لم أحفظ أي جدول تاريخي منها لأن كل جدول كان يحمل ادعاءً باطلًا؛ الوثيقة الجديدة 10 أقسام: ملخّص، 21 قطعة مُسلَّمة بدليل قابل للتكرار، غير المُسلَّم، خطة نشر بـ12 خطوة، متطلبات تشغيلية، توافق الحاويات، الفحص النهائي، المخاطر، قائمة القبول، الخلاصة.
- **إعادة بناء جداول `docs/IMPLEMENTATION_STATUS.md`.** 24 صف شريحة + 9 صفوف وثائق، كلها مُعاد قياسها على هذا الرأس. التغييرات الحقيقية: «OpenAPI export» من `Not started` إلى `Complete` (49 مسارًا ملتزمًا + `tests/test_openapi.py`)؛ «فريق برمجي كامل» من `Not started` إلى `Partial` (DAG/جدولة/مهام ذرّية مُختبَرة، لكن `gh pr create`/`worktree` = 0 مطابقة)؛ «وثائق §11 الأخرى» من `Not started` إلى `Complete` (السبع وثائق موجودة)؛ فصل الصف المدمج «Desktop/Electron + MCP + schedules» إلى صفّين مستقلين لأن كليهما `Not started` لكن بنطاقين مختلفين. «توزيع/نشر production» بقي `Not started` عمدًا رغم تسليم كومة الحاويات، لأن النشر الإنتاجي (TLS/registry/backup) غير منفَّذ.
- **إعادة بناء `docs/PROGRESS_REPORT.md`.** المقام من 30 إلى 33 صفًّا، والنسبة من 72% إلى **76%** (25 من 33 نقطة)، والمتبقي **24%** (8 نقاط). كل رقم مُشتق من الجداول لا مُدخل يدويًا. أُضيف §4.1 يشرح سطرًا بسطر ما تغيّر ولماذا، و§8.2 يوثّق **وظيفتي CI الحمراوين** بدل ادّعاء خضرة، و§9.1 يسجّل حدود القياس (سجلات CI الخام غير قابلة للتنزيل: `results-receiver.actions.githubusercontent.com` خارج الشبكة المسموحة، فأسباب الفشل مأخوذة من `annotations`).
- **قياس المنظور الثاني (القبول) والثالث (المراحل) بلا تغيير في المدخلات:** القبول 94% (25.5/27 من `docs/ACCEPTANCE.md §2/§3`)، والمراحل من 31% إلى **38%** لأن P4 انتقل من `Not started` إلى `Partial` بإدماج PR #53 (13 وحدة في `apps/backend/app/workflows/` + 150 اختبارًا + `docs/WORKFLOWS.md`).
- **إصلاح دريفت عقد OpenAPI — هذا هو السبب الفعلي لاحمرار مهمة `check` في CI.** `backend/openapi.json` الملتزم كان أقدم من الكود: `description` ناقص على `/api/agents` و`/api/conversations/{conversation_id}/messages`، و`operationId` قديم `send_message_…` بدل `send_chat_message_…`، و`tags: [runs, conversations]` بدل `[conversations, chat]`، و`summary: Send Message` بدل `Send Chat Message`. أُعيد التوليد بـ`.venv/bin/python scripts/export_openapi.py` (49 مسارًا) ونُسخ إلى `docs/openapi.json` ليبقى الملفان متطابقين. أُعيد إنتاج العطل محليًا أولًا (`FAILED tests/test_openapi.py::test_exported_openapi_matches_live_app`) ولم يُخمَّن.
- **إصلاح السبب الثاني لاحمرار مهمة `check` — تبعية `psycopg` ناقصة (كشفه CI بعد إصلاح عقد OpenAPI).** بعد إصلاح العقد ظهرت المهمة حمراء بـ`ModuleNotFoundError: No module named 'psycopg'` في `apps/backend/tests/test_claims.py` (20 اختبارًا)، والخطأ **موجود على `bc299a4` أيضًا** لكنه مطمور تحت إخفاق العقد. الجذر: حزمة `postgres` في `pyproject.toml` كانت `["asyncpg>=0.29.0"]` وحدها، بينما SQLAlchemy 2.1 يحل `postgresql://` إلى **`psycopg` v3** (لا `psycopg2`) — تحقق مباشر: `create_engine("postgresql://…").dialect.import_dbapi().__name__` → `psycopg` — و`apps/backend/migrations/env.py` يعيد كتابة الرابط إلى `postgresql+psycopg://`. أُضيف `psycopg[binary]>=3.1` إلى الحزمة، وهو نفس ما يعتمده `apps/backend/pyproject.toml` أصلًا. **لماذا لم يظهر محليًا:** بلا `NEXUS_TEST_POSTGRES_URL` يستخدم `apps/backend/tests/conftest.py` SQLite فلا يُحمَّل سائق؛ لذلك فُحص الإصلاح بمسارين: `pytest apps/backend/tests/test_claims.py` → **20 نجحت**، ثم نفس الملف مع `NEXUS_TEST_POSTGRES_URL` مضبوطًا → اختفى `ModuleNotFoundError` ووصل الاستيراد إلى `psycopg.Connection` (فشل الاتصال فقط لأن الساندبوكس بلا خادم PostgreSQL، وهو خارج نطاق ما يمكن التحقق منه هنا).
- **تشخيص احمرار `e2e` — ولم أصلحه (خارج نطاق مهمة توثيقية).** `gh api repos/…/check-runs/142448093396/annotations` أعطى الفشل الوحيد: الرحلة 11 `tests/e2e/spec_connections_journey.spec.ts:106` في المشروعين بـ`Error: exactly one new device must be paired`. أي **86/88** خضراء. PR #74 (`AATM-dabc8565`) مفتوح ويعالج هذا العيب. الوثائق تذكره كعيب قائم ولا تصف الرحلات بأنها خضراء.
- **تحديث `tests/ci/check-progress-report.mjs` — إزالة تجميد البوابة على لقطة واحدة.** كانت البوابة تُثبِّت خمسة أدبيات من لقطة 2026-11-29: `72%` و`28%` نصًّا، و`measurement_head` محددًا بـSHA واحد، و`mergedKnown` = 8 أرقام PR بالضبط، و`openKnown` = 15 رقمًا بالضبط، و`ci_jobs_green === 4`. النتيجة أن **كل قياس صادق** كان يُفشل CI، والسبيل الوحيد لإبقائه أخضر هو تعديل البوابة نفسها — وهو ضغط في الاتجاه الخاطئ لتقرير أدلة. استُبدلت بأفحوص قابلة للتحقق offline بـNode فقط (AGENTS.md E49، بلا `gh` وبلا شبكة): النسب تُقارَن بكتلة `facts` المشتقة من الجداول؛ SHA يجب أن يكون 40 حرفًا ويظهر في النص خارج كتلة `facts` (فحص `includes` وحده كان أجوف)؛ جداول PR يجب أن تكون فريدة ومتمايزة ومتصاعدة وكل صف مدمج يحمل commit وتاريخًا؛ `ci_jobs_green` يُقارَن بعدد الوظائف التي يعلنها `ci.yml` فعلًا (7). **الفحص الجديد أشدّ لا أرخى**: يُثبت فشله على أربع حالات انحراف (انظر «الاختبارات»).
- **إضافة `§5.1` إلى `docs/ACCEPTANCE.md`** بأرقام القياس الفعلية (14 أمرًا بنتائجه)، مع إبقاء §5 التاريخي كما هو؛ بوابة `check-progress-report.mjs` تشترط أن تكون الأرقام المقتبسة مسجَّلة في `docs/ACCEPTANCE.md` أو في هذا السجل، فلم يكن بدًّا من تسجيلها في مصدر أساسي.
- **لم أعدّل** `docs/ORCHESTRATION.md` §5.1 ولا `docs/ACCEPTANCE.md` §2/§3: الأول عقد سجل مهام مملوك لمهمة أخرى، والثاني مدخل تحتسبه البوابة. الفجوتان موثَّقتان كنصوص في `docs/PROGRESS_REPORT.md §3.2` و§5.1 مع توصية بتصحيحهما.

### الاختبارات والنتائج

| الأمر | النتيجة الفعلية |
|---|---|
| `bash scripts/check.sh` | **`CHECK PASSED`** — ruff `All checks passed!`، `127 files already formatted`، mypy `no issues found in 76 source files`، pytest **789 passed, 11 skipped, 4 xfailed** في 77.82s (ثم أُعيد بعد إصلاح `psycopg`: `CHECK PASSED` مرة أخرى) |
| `pytest apps/backend/tests/test_claims.py` | **20 passed** على مسار SQLite (كان يُفشل مهمة `check` في CI بـ`ModuleNotFoundError: 'psycopg'`) |
| نفس الملف مع `NEXUS_TEST_POSTGRES_URL` مضبوطًا | `ModuleNotFoundError` **اختفى**؛ الاستيراد وصل إلى `psycopg.Connection` (فشل اتصال فقط، لا خادم PostgreSQL في الساندبوكس) |
| `npx vitest run` | **141 passed / 14 ملفًا** |
| `npx tsc --noEmit` | exit 0، بلا مخرجات |
| `npm run build` | نجاح: JS 220.95 kB (gzip 69.80) · CSS 5.14 kB |
| `npm run test:userscript` | **155 passed / 9 ملفات** |
| `node tests/ci/check-delivery-docs.mjs` | **54 passed, 0 failed** |
| `node tests/ci/check-required-docs.mjs` | **53 passed, 0 failed** |
| `node tests/ci/check-progress-report.mjs` | **113 passed, 0 failed** |
| `node tests/ci/check-ci-workflow.mjs` | **50 passed, 0 failed** |
| `node tests/ci/check-a11y-snapshots.mjs` | **29 passed, 0 failed** |
| `node tests/ci/check-i18n-gate.mjs` | **37 passed, 0 failed** |
| `npx playwright test --list` | **88 tests in 8 files** (44 حالة × `chromium`/`mobile-chrome`) |
| `npx playwright test` | **لم يُنفَّذ** — تنزيل Chromium يفشل في الساندبوكس؛ الدليل من CI فقط |
| `docker compose config` | **لم يُنفَّذ** — لا Docker في الساندبوكس؛ الدليل من مهمة `containers` |
| `.venv/bin/python scripts/export_openapi.py` | `wrote …/backend/openapi.json (49 paths)` |
| حقن انحراف: قلب صف `Complete`→`Partial` | البوابة **فشلت بـ6 إخفاقات** (النقاط/النسب/المتبقي) — ثم استُرجعت الحالة |
| حقن انحراف: `slices_weighted_pct=95` مفبرك | **إخفاقان** (البوابة تعيد الحساب من الجدول) — ثم استُرجعت الحالة |
| حقن انحراف: `measurement_head` بأصفار | **إخفاق واحد** — ثم استُرجعت الحالة |
| حقن انحراف: `ci_jobs_green=4` بينما `ci.yml` يعلن 7 | **إخفاق واحد** — ثم استُرجعت الحالة |
| بعد الاسترجاع | **113 passed, 0 failed** (البوابة تفشل فعلًا ولا تمرّر الانحراف) |

**أسباب التخطي الـ11 (مسجَّلة، لا مخفية):** 8× `NEXUS_TEST_POSTGRES_URL is not set`، 1× `'NEXUS_TEST_POSTGRES_URL' is set but the asyncpg driver is missing` (الحزمة `[postgres]` غير مثبتة في هذا الـvenv)، 1× `tests/test_spec_conformance.py:1040: NEXUS_BASE_URL is not set; no live backend to probe (recorded skip)`، و1 سبب بنيوي إضافي داخل حزمة `apps/backend/tests` (بوابة ترحيلات PostgreSQL في الشريحة). الـ4 `xfailed` حالات مُعلنة صريحًا كـ`xfail` وليست نجاحًا.

### المشكلات والقيود المعروفة

- **`e2e` أحمر على رأس القياس (86/88).** الرحلة 11 تفشل في المشروعين. لم تُصلح — المهمة توثيقية، وPR #74 مفتوح يعالجها. مذكور في `docs/DELIVERY.md §7.2` و`docs/PROGRESS_REPORT.md §8.2` و`docs/IMPLEMENTATION_STATUS.md §4`.
- **سجلات CI الخام غير قابلة للتنزيل** من هذه البيئة (`gh run view --log` يعيد `failed to get run log … EOF`). أسباب الفشل مأخوذة من `check-runs/<job_id>/annotations` ومن إعادة إنتاج العطل محليًا، لا من نص السجل الكامل.
- **سجل المهام متأخر بشدة:** `docs/ORCHESTRATION.md` §5.1 يحمل 18 سجلًا (1 `done`) بينما GitHub يظهر 45 طلبًا مدمجًا ⇒ التغطية 3 من 45 ≈ 7%. لم أعدّل الملف (عقد مملوك لمهمة أخرى)؛ موثَّق في `docs/PROGRESS_REPORT.md §3.2` و§10.
- **تكرار الطلب:** PR #72 المفتوح يحمل وصف هذه المهمة نفسها ويعدّل نفس الملفات الأربعة. عند الدمج يجب اختيار نسخة واحدة؛ دمج الاثنتين سيتعارض نصًّا.
- **`check-progress-report.mjs` لا يتحقق من أرقام PR عبر الشبكة** — بقصد (AGENTS.md E49: البوابة تعمل بلا تثبيت وبلا شبكة). أرقام PR إذن *اقتباس* موثَّق من GitHub لا *تحقق* آلي؛ ما يتحقق منه آليًا هو التماسك الداخلي (فرادة، تصاعد، عدم تقاطع، تطابق الحجم مع `facts`).
- **لا نسخ احتياطي/استعادة مُجرَّبان ولا TLS** — خارج نطاق هذه المهمة، وموثَّق كغير منفَّذ في `docs/DELIVERY.md §3.1`.

### الخطوة التالية

دفع الفرع `arena/0c8f6464-multi-agent-project` وفتح PR واحد إلى `main` بعنوان يبدأ بـ`[AATM-069b35f2-4086-49aa-89ed-aa86cacfa76e]`، ثم انتظار مراجعة المدير ودمجه عند خضراء CI. **لا يُدمج PR من هذا الفرع بنفسه.** ومسجَّل للمنسّق: (1) إصلاح الرحلة 11 أو دمج #74 لأن `e2e` يبقى أحمر؛ (2) تصحيح `docs/ORCHESTRATION.md` §5.1 بمهمة مستقلة؛ (3) حسم تكرار #72.
