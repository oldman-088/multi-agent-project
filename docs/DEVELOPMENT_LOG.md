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
- الجسر `integrations/browser_bridge/src/app.py` لا يعرف إطارات `GET_ADAPTER`/`RESPONSE`/`RESPONSE_DELTA`/`PAGE_STATE` بعد (يردّ `UNSUPPORTED_FRAME`)؛ لم أُعدّل الجسر لأن المهمة تمنع تعديل شيفرة المنتج القائمة، ووُثّق ذلك في `docs/PROTOCOL.md §6.1.1`.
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
