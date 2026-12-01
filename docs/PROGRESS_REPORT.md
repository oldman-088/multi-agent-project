# تقرير سير العمل ونسبة الإكمال — NEXUS AGENT OS

> **معرّف المهمة:** `AATM-069b35f2-4086-49aa-89ed-aa86cacfa76e` · **العامل:** Worker 5 — General Engineer
> **تاريخ القياس:** 2026-12-01 (UTC) · **رأس القياس:** `main` عند `bc299a42db4240c4a43e2cc0f31e663dc51713dc` (دمج PR #53)
> **طبيعة التقرير:** قياس وقائعي حصريًا. كل رقم أدناه له مرجع في المستودع أو في سجلات GitHub، ولا يُدَّعى إنجازٌ بلا دليل.
> **ملاحظة أساس قابلة للتتبع:** نصّ المهمة ذكر `e90f2efa618e575698ccb1195f7049da2a60a976` كأساس لـ `main`؛ الفحص المُلزَم في بداية الجلسة (`git fetch origin main` ثم `git checkout -B main origin/main` ثم `git pull --ff-only` ثم `git rev-parse HEAD`) أعاد `bc299a42db4240c4a43e2cc0f31e663dc51713dc`، والـ SHA المتوقَّع **غير موجود** في المستودع (`git cat-file -t` → `fatal: could not get object info`). سُجِّل الانقطاع ولم يُصنَع الأساس: أُنجز كل القياس على الرأس الفعلي المذكور هنا.

---

## 0. الملخّص التنفيذي

| المؤشر | القيمة | المصدر |
|---|---|---|
| **نسبة إكمال المشروع المعتمدة** | **76%** | §4 أدناه (شرائح `docs/IMPLEMENTATION_STATUS.md` §1 + §2) |
| **الأعمال المتبقية** | **24%** (8 من 33 نقطة) | §4 و §7 |
| نسبة اكتمال مراحل `docs/SPEC.md` §6 وفق DoD | 38% | §6 |
| نسبة مصفوفة القبول في `docs/ACCEPTANCE.md` §2 + §3 | 94% | §5 |
| طلبات السحب المدمجة على `main` | 45 من 51 (88%) | §2 |
| طلبات السحب المفتوحة | 6 من 51 (12%)، منها 2 (33%) متعارضة | §3 |
| سجل المهام: `done` / `in_progress` / `ready` / `blocked` | 1 / 1 / 16 / 0 | §3.1 |
| سجل المهام بعد المواءمة مع GitHub | 3 `done` من 18 = 17% | §3.2 |
| الاختبارات | 789 نجحت، 11 متخطًّى بسبب مُسجَّل (بايثون) + 141 اختبار واجهة + 155 userscript | §8 |
| CI على رأس القياس | 7 وظائف، **5 خضراء و2 حمراوان** (run `46590711183`) | §8 |
| اختبارات Playwright المجموعة | 88 (44 × مشروعان)، **86 خضراء و2 حمراوان** في CI | §8 |

**الخلاصة في ثلاث جمل:** النواة الخلفية والأمامية مُسلَّمة ومغطاة ببوابات ناجحة محليًا (789 + 141 + 155 اختبارًا)، وبند وثائق `docs/SPEC.md §11` صار مغلقًا بالكامل بعد التزام مخرَج OpenAPI في PR #57 وتصحيح دريفته المتقادم في هذا الفرع. لكن الرقم 76% لا يعني قرب نهاية المنتج: المتبقي مركّز في حلقة الفريق بـ`git worktree`/draft PR، وعزل تنفيذ الطور P5، وP6 (ذاكرة/معرفة/MCP/جدولة)، والنشر الإنتاجي الموثوق. وأخطر ما في الأرقام ليست قيمها بل **حالتان حمراوان على رأس القياس**: مهمة `check` كانت حمراء بعقد OpenAPI متقادم (أُصلحت هنا)، ومهمة `e2e` **ما زالت حمراء** بعيب منتج في الرحلة 11 لم تُصلحه هذه المهمة (§8.1)؛ فلا يجوز قراءة هذا التقرير كشهادة خضرة كاملة.

---

## 1. المنهجية وقواعد الحساب

**المصادر الحصرية للأرقام** (لا شيء من خارجها):

1. `docs/SPEC.md` — المواصفة المرجعية (الشرائح، المراحل §6، البوابات §9، الوثائق §11).
2. `docs/IMPLEMENTATION_STATUS.md` — جدول حالة الشرائح (§1) وجدول حالة الوثائق (§2).
3. `docs/ACCEPTANCE.md` — مصفوفة المتطلبات (§2) والرحلات الثماني (§3) وسجلّ الأوامر المنفذة (§5 و§5.1).
4. `docs/ORCHESTRATION.md` — سجل المهام (§5.1) وقائمة الجاهز (§5.2).
5. `docs/DEVELOPMENT_LOG.md` و`docs/SPEC_CONFORMANCE.md` و`docs/RUNBOOK.md`/`docs/DELIVERY.md` — سجلات الجلسة والفجوات المعلنة.
6. GitHub: قائمة طلبات السحب وحالات الفحص (`gh pr list --state all`)، ونتائج CI (`gh run view`، و`gh api …/jobs`، و`annotations` للـjob الفاشل).
7. الشجرة نفسها عند رأس القياس: وجود المسارات من عدمه، وإعادة تشغيل البوابات محليًا (§8).

**قواعد الحساب:**

- **الوحدة:** صَفّ في جدول حالة قائم في المستودع (لا اختراع وحدة جديدة). الصَّفّ يُحتسب فقط إذا كان مغطى بـ«مسار موجود + اختبار/بوابة موثقة» ليكون `Complete`، وفق تعريف `docs/SPEC.md` §3.3 و§11.
- **الأوزان:** `Complete` = 1.0، `Partial` / `Partially Complete` = 0.5، `Not started` = 0.0، `Blocked` = 0.0 (المتوقفة لا تُكافأ)، `Deferred (SPEC §2.2)` = خارج البسط والمقام في منظور القبول فقط (لأن §2.2 يُخرجها من نطاق MVP).
- **قاعدة التعارض:** إذا وصفت وثيقتان القطعة ذاتها بحالتين مختلفتين، **تُعتمد الأشد** (الأدنى)، استنادًا إلى `AGENTS.md` §2 («Evidence-Only Reporting») و`docs/SPEC.md` §3.3 («Radical honesty»). كل حالة رُجِّحت فيها تُذكر صراحة مع الدليل في §5.
- **التقريب:** أقرب عدد صحيح (نظام النصف لأعلى)، وتُعرض الكسور قبل التقريب في جدول §4 لكي تكون قابلة لإعادة الحساب يدويًا.
- **التجديد:** هذه الأرقام مُولَّدة آليًا من الوثائق عند الكتابة، ويوجد اختبار بوابة (`tests/ci/check-progress-report.mjs`) يعيد حسابها ويقارنها بالتقرير؛ إن تغيّرت أحد الجداول دون تحديث التقرير تفشل البوابة.
- **فصل الأدوار:** حلقة `git worktree`/draft PR ومحرك الـDAG كلاهما **داخل صف واحد** (فريق برمجي كامل) لأن الجدول الحاكم يعرّفهما كذلك؛ لا أضيف صفوفًا جديدة لرفع النسبة، وأي تغيير في تصنيف صف يُبرَّر بدليل نصّه أدناه.

**ما لا يفعله هذا التقرير:** لا يحوّل أي `Partial` إلى `Complete`، لا يعتبر وجود واجهة/ملف إنجازًا، لا ينقل أرقام CI التاريخية من `docs/RUNBOOK.md`/`docs/DELIVERY.md` كتقرير عن رأس القياس، ولا يذكُر أي قيمة سرّية أو حيّة (§9).


---

## 2. طلبات السحب المدمجة على `main` (الوقائع)

العدد الإجمالي لطلبات السحب: **51** — منها **45 مدمجة (88%)** و**6 مفتوحة (12%)**. العدّ من `gh pr list --state merged` و`--state open` عند 2026-12-01. الجدول أدناه هو القائمة الكاملة للطلبات المدمجة، مرتّبة برقم الطلب؛ كل صف يحمل commit الدمج وتاريخه وعدد ملفاته وحجم تغييره، وكلها مأخوذة من GitHub لا من سجل جلسة.

| # | معرّف AATM | تاريخ الدمج (UTC) | commit الدمج | الملفات | ما سُلّم فعليًا |
|---|---|---|---|---|---|
| #10 | `AATM-7a3d63bb` | 2026-11-28 22:44 | `04cfc21` | 3 (+1127/-0) | Spec conformance suite: events, RBAC isolation, Tool Gateway policy, kill switch |
| #12 | `AATM-7b3c02d3` | 2026-11-27 21:55 | `c3c8a1b` | 7 (+861/-0) | Add E2E user journeys and CI integration |
| #18 | `AATM-554a885b` | 2026-11-28 21:00 | `18b22d3` | 8 (+1075/-1) | Add shared task manifest validator + orchestration contract |
| #19 | `AATM-3d1b3ad9` | 2026-11-28 21:21 | `fd2ad42` | 21 (+4780/-15) | Wire ChatPage/AgentsPage to apiClient per docs/API.md |
| #20 | `AATM-24930b64` | 2026-11-28 22:17 | `283f5f4` | 5 (+1166/-0) | إتمام وثائق التسليم والتشغيل: docs/RUNBOOK.md + docs/DELIVERY.md |
| #21 | `AATM-571d97a2` | 2026-11-28 23:14 | `7d26429` | 71 (+12349/-413) | Final integrated system acceptance verification and full-flow suite |
| #22 | `AATM-2d29eada` | 2026-11-29 07:13 | `51edbe8` | 13 (+658/-3) | Add required development and security documentation |
| #23 | `AATM-b471b472` | 2026-11-29 07:26 | `5f5dd60` | 7 (+1209/-0) | Add required SPEC §11 documentation (7 files) |
| #24 | `AATM-1ddb2e73` | 2026-11-29 07:41 | `1fce5ed` | 3 (+100/-2) | Complete production deployment guidance |
| #25 | `AATM-4d7de18b` | 2026-11-29 07:48 | `bb3c669` | 5 (+819/-16) | Concurrency/load acceptance tests for run creation, per-run sequence, and WS replay |
| #26 | `AATM-2a595187` | 2026-11-29 08:07 | `558e0c9` | 16 (+1027/-161) | axe/WCAG accessibility suite for every frontend page in ar/en/fa |
| #27 | `AATM-5964a0cf` | 2026-11-29 07:56 | `c715ea2` | 5 (+917/-3) | إعداد تقرير سير العمل ونسبة الإكمال (docs/PROGRESS_REPORT.md) |
| #28 | `AATM-50a53336` | 2026-11-29 08:33 | `01429ff` | 1 (+71/-0) | Add real-browser axe accessibility tests |
| #29 | `AATM-cd55e4a7` | 2026-11-29 09:11 | `06a3734` | 16 (+1599/-62) | عناصر التشغيل الفعلية للحاويات: صور backend/frontend + compose مع PostgreSQL وفحوص صحة |
| #30 | `AATM-b6878eeb` | 2026-11-29 08:54 | `f4d5d39` | 5 (+1257/-89) | Add mixed-load soak stability suite and fix memory, sequencing, and approval races |
| #31 | `AATM-c89ae6a5` | 2026-11-29 09:36 | `8dfda23` | 1 (+47/-0) | Build multilingual RTL frontend (EN/AR/FA) per docs/SPEC.md |
| #32 | `AATM-c5db7384` | 2026-11-29 11:45 | `47068b2` | 10 (+350/-18) | Add secure browser bridge entrypoint |
| #33 | `AATM-fe0e143b` | 2026-11-29 09:50 | `d2aaa07` | 12 (+680/-181) | Protect run conversation tenant boundaries |
| #34 | `AATM-bc6c64fe` | 2026-11-29 11:44 | `4e35b7b` | 9 (+1661/-0) | Conflict-free DAG scheduling (build_dag, schedule_tasks) and the run_qa_checks merge gate |
| #35 | `AATM-09e90d23` | 2026-11-29 11:48 | `58f6078` | 35 (+1983/-3) | إكمال التغطية اللغوية (ar/en/fa) واختبارات axe ولقطات RTL/LTR |
| #36 | `AATM-975abde9` | 2026-11-29 12:03 | `c8ec9e9` | 5 (+1497/-9) | Add black-box SPEC compliance tests |
| #42 | `AATM-7b83080a` | 2026-11-29 12:06 | `24793a6` | 4 (+858/-1603) | تدقيق الاعتماديات وإصلاح الثغرات المحلولة (patch 8 npm vulnerabilities) |
| #43 | `AATM-7ab57eb7` | 2026-11-29 13:06 | `0a31c08` | 50 (+6308/-21) | Userscript integration: loopback bridge client, streaming reader, mock adapter |
| #45 | `AATM-bb958d71` | 2026-11-29 12:33 | `bf74aa6` | 5 (+1333/-1) | Orchestration scheduler engine + state transition log (orchestrator/scheduler.py, orchestr |
| #46 | `AATM-d6454199` | 2026-11-29 12:42 | `d78e508` | 10 (+477/-7) | تهيئة بيئة التشغيل والحاويات: Dockerfile وdocker-compose.yml و.env.example بتشغيل أمر واحد |
| #47 | `AATM-c5f09e05` | 2026-11-29 13:27 | `dbd45a1` | 3 (+1531/-4) | تكامل شامل لربط محرك التنسيق بالقطع المنجزة |
| #48 | `AATM-4fe98418` | 2026-11-29 13:28 | `139761c` | 1 (+942/-0) | اختبارات محرك التنسيق للتوازي وإعادة المحاولة والإعادة |
| #49 | `AATM-5f5011dd` | 2026-11-29 13:50 | `8559b28` | 3 (+807/-1) | اختبارات تغطية اللغات الثلاث (EN/AR/FA) وصحة RTL وإمكانية الوصول |
| #50 | `AATM-f85a766e` | 2026-11-29 13:44 | `2f8135e` | 2 (+916/-1) | اختبارات التزامن لمحرك التنسيق وجدولة المهام |
| #51 | `AATM-d3daa0d6` | 2026-11-29 13:57 | `b49a8a7` | 15 (+315/-71) | إصلاح طلب السحب #11: مسار الأحداث المستقل (events_router) وإزالة أسرار الاختبار |
| #53 | `AATM-d3cdf2b0` | 2026-12-01 06:28 | `bc299a4` | 36 (+4329/-17) | إكمال محرك التنسيق: DAG محدود، مطالبات ذرّية، إعادة تخطيط بميزانية |
| #54 | `AATM-ff16ea9a` | 2026-12-01 06:27 | `c02d690` | 7 (+395/-106) | تثبيت عقد API للواجهة الخلفية |
| #55 | `AATM-bdc75989` | 2026-11-30 14:04 | `324eb36` | 8 (+1217/-8) | test: PostgreSQL parity check for Alembic migrations and schema |
| #57 | `AATM-c41203d0` | 2026-12-01 06:25 | `5127fcb` | 12 (+13182/-7) | Export OpenAPI contract and add production configuration guards |
| #58 | `AATM-2a3591a0` | 2026-11-30 14:59 | `36d2b6f` | 9 (+1948/-3) | Claude connections, provider routing and the browser wall |
| #59 | `AATM-7a462eb1` | 2026-11-30 16:29 | `7e7d13a` | 19 (+1792/-24) | Userscript: agent-mode commands, delta streaming, and the mock adapter failure modes |
| #60 | `AATM-d4720003` | 2026-12-01 06:24 | `9735124` | 5 (+883/-3) | إعداد هيكل الواجهة الخلفية وعقد API.shared |
| #61 | `AATM-12a90027` | 2026-11-30 15:55 | `0ea5e9f` | 1 (+134/-0) | Add browser bridge E2E journey |
| #62 | `AATM-de3c75f2` | 2026-11-30 18:03 | `335630a` | 14 (+1150/-72) | Wire axe/RTL screenshots into CI and complete SPEC §11 |
| #63 | `AATM-9d7d7ce1` | 2026-11-30 17:49 | `b41ed31` | 1 (+1170/-0) | Add stability & resilience tests for the orchestration engine |
| #64 | `AATM-890f4833` | 2026-11-30 17:35 | `abc34e2` | 5 (+368/-49) | توثيق النشر الموثوق للإنتاج واختباره |
| #65 | `AATM-bb56eb8f` | 2026-12-01 06:23 | `a4113e2` | 28 (+2631/-237) | Complete EN/AR/FA language coverage and final accessibility checks |
| #66 | `AATM-5b8d7a5f` | 2026-11-30 19:26 | `fb25bbf` | 11 (+2122/-8) | توسيع رحلات E2E الشاملة: الدردشة والوكلاء والاتصالات والتشغيل |
| #69 | `AATM-dabc8565` | 2026-12-01 06:20 | `ac096d2` | 12 (+2952/-200) | feat(browser_bridge): standalone WebSocket runner with pairing, sessions, wait queue and r |
| #70 | `AATM-5f2600aa` | 2026-11-30 22:13 | `50f6c4c` | 5 (+141/-2) | Record blocked production validation |

**قراءة نقدية للعدد:** «88% من الطلبات مدمجة» **ليس** مقياس إنجاز يقترب من نسبة الشرائح (76%) ولا من نسبة المراحل (38%)، لأنه يعكس توزيع العمل على الطلبات لا حجمه: PR #21 وحده 71 ملفًا و+12349 سطرًا، وPR #57 وحده +13182 سطرًا، وPR #43 خمسون ملفًا. الطلبات المفتوحة الستة ليست 6 قطع عمل ناقصة بالضرورة (انظر §3.3).

**ملاحظة تتبّع:** قائمة الطلبات تغيّرت منذ لقطة 2026-11-29 (كانت 8 مدمجة و15 مفتوحة). الفرق ليس تصحيحًا رقميًا بل **عمل حقيقي دخل بين اللقطتين**: 37 طلبًا دُمج. لذلك لا يجوز إعادة استخدام أي رقم من تلك اللقطة كتقرير عن هذا الرأس.

## 3. سجل المهام وحالة الطابور

### 3.1 كما هو مكتوب في `docs/ORCHESTRATION.md` §5.1

18 سجلًا، والحالات: **`ready` = 16**، **`in_progress` = 1**، **`done` = 1**، **`blocked` = 0**، **`failed` = 0**. (§5.2 تعيد سرد الـ16 كاملة، فتتفق مع §5.1 — تحقّق آلي.)

- نسبة `done` في السجل = 1 / 18 = **5.6% ≈ 6%**.
- السجل لا يحتوي سجلًا واحدًا بحالة `blocked` أو `failed`، مع أن ثلاثة طلبات كانت متوقفة بعارض ميكانيكي صريح في اللقطة السابقة (§3.2 يبيّن أن هذا قصور في السجل لا واقِع).

### 3.2 المواءمة مع GitHub (تصحيح الأرقام)

| الحالة في السجل | السجل | الواقع على `main` | الحكم |
|---|---|---|---|
| `ready` | `AATM-7a3d63bb` | طلبه **#10 مدمج** (`04cfc21`) | السجل متأخر؛ الصحيح `done` |
| `in_progress` | `AATM-554a885b` | طلبه **#18 مدمج** (`18b22d3`) | السجل متأخر؛ الصحيح `done` |
| `done` | `AATM-7b3c02d3` | طلبه **#12 مدمج** (`c3c8a1b`) | صحيح |

بعد التصحيح: **3 `done` من 18 = 16.7% ≈ 17%** بدل 6%.

**نقص تغطية السجل (واقعة تفاقمت، لا انحسّت):** GitHub يظهر **45 طلبًا مدمجًا**، والسجل يحمل **18 سجلًا** منها 3 قابلة للمطابقة مع طلب مدمج. أي أن السجل يغطي **3 من 45 = 6.7%** من الأعمال المدمجة الفعلية. اللقطة السابقة قاست 3 من 8 = 38%؛ الانخفاض ليس تراجعًا في السجل بل نموًّا في العمل المُدمج بين اللقطتين. **لا يجوز استخدام نسبة «المهام المنجزة» في السجل مقياسًا لإنجاز المشروع**، وقد استُخدمت هنا كقياس «نضج التنسيق» فقط. تصحيح السجل عمل مستقل خارج نطاق هذه المهمة (عقد `docs/ORCHESTRATION.md` مملوك لمهمة أخرى) ومسجَّل في §10 البند 2.

### 3.3 الطلبات الستة المفتوحة: تصنيف وسبب توقّف كل قطعة

العدد انخفض من 15 إلى **6**. القائمة الكاملة من `gh pr list --state open`، وحالة الدمج من `mergeable`:

| # | معرّف AATM | الملفات | الحالة (mergeable) | الموضوع | التصنيف | سبب التوقف الملموس |
|---|---|---|---|---|---|---|
| #44 | `AATM-c8ad7611` | 15 | **CONFLICTING** | بوابة تدقيق الاعتماديات + نصائح backend | **`blocked`** | تعارض دمج صريح مع `main`؛ جذر التعارض ملفات `package.json`/`package-lock.json` التي تغيّرت في #42/#57 |
| #52 | `AATM-90e02f15` | 15 | **CONFLICTING** | توحيد عقد API: أسطح الوكلاء والدردشة | **`blocked`** | تعارض دمج صريح؛ نطاقه جزئيًا مُنفَّذ أصلًا في #54 (`backend/app/api_contract.py`) |
| #71 | `AATM-5375bb79` | 0 | MERGEABLE | «Multi-agent project changes» | **`pending` — بلا تغيير** | طلب بلا أي ملف (`changedFiles = 0`)؛ لا نطاق يمكن مراجعته |
| #72 | `AATM-73d02a27` | 8 | MERGEABLE | تحديث وثائق التسليم (وصف مطابق لهذه المهمة) | **`pending` — تكرار** | يعدّل نفس الملفات الأربعة لهذه المهمة؛ يجب اختيار نسخة واحدة لا دمج الاثنتين |
| #73 | `AATM-5375bb79` | 14 | MERGEABLE | إغلاق ثغرات مطابقة الصندوق الأسود | **`pending`** | ينتظر مراجعة؛ نطاقه مكمّل لا متعارض |
| #74 | `AATM-dabc8565` | 11 | MERGEABLE | إصلاح رحلات الجسر في CI (OpenAPI، رمز الاقتران، سباق الدردشة) | **`pending` — يفتح الأحمر** | يعالج العيب الذي يُبقي مهمة `e2e` حمراء (§8.1)؛ لم يُدمج عند كتابة هذا التقرير |

**إحصاءات الطابور (كلها من الجدول أعلاه):**

- **`blocked` (2 من 6 = 33%):** #44 و#52 بتعارض دمج صريح `CONFLICTING`.
- **`pending` (4 من 6 = 67%):** #71 (بلا ملفات)، #72 (تكرار لهذه المهمة)، #73، #74.
- **`superseded` (مستبدَل): 0 من 6.** الطلبات الخمسة عشر السابقة أُغلقت أو دُمجت كلها؛ لا يوجد في القائمة المفتوحة طلب نطاقه مُنفَّذ أصلًا على `main`.

## 4. نسبة الإكمال المعتمدة: حساب من جدول الحالة (المنظور الأول)

المقام = 33 صَفًّا مُعرَّفًا في المستودع: 24 صفًّا في `docs/IMPLEMENTATION_STATUS.md` §1 + 9 صفوف في §2. الحالات كما هي مكتوبة نصًا (تُقرأ آليًا بالبوابة، لا يدويًا):

| المجموعة | `Complete` | `Partial` | `Not started` | `Blocked` | الإجمالي |
|---|---|---|---|---|---|
| شرائح §1 | 11 | 10 | 3 | 0 | 24 |
| وثائق §2 | 9 | 0 | 0 | 0 | 9 |
| **المجموع** | **20** | **10** | **3** | **0** | **33** |

**النقاط المرجَّحة:** 20 × 1.0 + 10 × 0.5 + 3 × 0.0 = **25.0** من 33.

**الحساب:** نسبة الإكمال = 25 ÷ 33 = 75.76% ≈ **76%** — والمتبقي = 8 ÷ 33 = 24.24% ≈ **24%**

### 4.1 ما تغيّر عن لقطة 2026-11-29 (72% → 76%)، سطرًا بسطر

الرقم ارتفع بثلاثة تغييرات **حقيقية** في جدول الحالة، لا بإعادة تصنيف ذاتية. المقام نفسه تغيّر (30 → 33) لأن صفين جديدين فُصلا عن صفوف مدمجة، وصفًّا وثائق أُضيف؛ فالرقم لا يُقارن مباشرة إلا بعد هذه التوضيحات:

| التغيير | من | إلى | الدليل |
|---|---|---|---|
| «فريق برمجي كامل» | `Not started` | `Partial` | `backend/app/orchestrator/{dag,scheduler,qa}.py` + `apps/backend/app/workflows/` (13 وحدة) + `tests/orchestrator/` و`apps/backend/tests/` (150 اختبارًا) + `run_qa_checks` في CI. **الناقص:** `git worktree`/`gh pr create` = 0 مطابقة. |
| «OpenAPI export مُلتزم» | `Not started` (مدموجًا في صف wider) | `Partial` ثم `Complete` | `backend/openapi.json` + `docs/openapi.json` (49 مسارًا) + `scripts/export_openapi.py` + `tests/test_openapi.py` التي تُلزم التطابق مع التطبيق الحيّ. أُعيد التوليد في هذا الفرع (§8.1). |
| «توزيع/نشر production» | `Not started` | `Not started` (بلا تغيير) | الكومة المحلية بالحاويات مُسلَّمة ومُختبَرة في CI، لكن **النشر الإنتاجي** (TLS، registry، نسخ احتياطي مُجرَّب) غير منفَّذ ⇒ الصف يبقى `Not started` عمدًا. |
| «Desktop/Electron» و«MCP + schedules/knowledge» | صف واحد مدمج | صفّان مستقلان | كلاهما `Not started`، وفصلهما يمنع صفًّا واحدًا من تمثيل ثلاثة نطاقات مختلفة الحالة عبر الزمن. |
| وثائق §2 | 8 `Complete` + 1 `Not started` | 9 `Complete` | الوثائق السبع المتفرقة أُدمجت في صف واحد `Complete` (كلها موجودة)، ومخرَج OpenAPI صار صفّه `Complete` مستقلًا. |

**لماذا لا يكون الرقم أعلى من ذلك:** أربعة صفوف ما زالت `Partial` بحدود ملموسة غير قابلة للنقاش: ناقل أحداث داخل-العملي (لا Redis/RabbitMQ)، مزوّدات بلا اختبار حيّ (OpenAI-compatible مُنشئ حتمي)، حلقة `git worktree`/PR غير منفَّذة، ورحلات Playwright **حمراء فعليًا** على هذا الرأس (§8.1). لا شيء منها قابلة للترقية إلى `Complete` بجهد توثيقي.

### 4.2 تفصيل المتبقي (8 نقاط) لكل قطعة، وسببها

| القطعة | حالتها | نقاطها | سبب عدم الاكتمال (نصًا من `docs/IMPLEMENTATION_STATUS.md`) | الدليل الإضافي عند رأس القياس |
|---|---|---|---|---|
| المحادثات/التشغيلات/الأحداث | `Partial` | 0.5 | الـ fan-out لحظي داخل العملية، لا ناقل متعدد النسخ | لا Redis/RabbitMQ في `backend/app/events/bus.py` |
| تكافؤ PostgreSQL | `Partial` | 0.5 | لا نشر إنتاج على PostgreSQL، ولا `downgrade -1` عليه، ولا ترقية على قاعدة فيها بيانات | الاختبار يعمل في CI (خدمة postgres مضبوطة) لكن يُتخطّى محليًا بـ`NEXUS_TEST_POSTGRES_URL` (9 تخطيات مسجَّلة) |
| موصلات النماذج (Ollama / OpenAI-compatible) | `Partial` | 0.5 | لم يُختبر مزود حيّ؛ `OpenAICompatibleConnection` مُنشئ حتمي لا ينفذ نداء HTTP | لا اختبار مزوّد حيّ مسجَّل في `docs/ACCEPTANCE.md` §5.1 |
| خدمة الجسر (Bridge) | `Partial` | 0.5 | تشغيل المشغّل كخدمة نظام غير موثَّق؛ **ورحلة 11 حمراء في E2E** | `integrations/browser_bridge/src/app.py` موجود ومُختبَر؛ فشل الرحلات في §8.1 |
| المستخدم النصي (userscript) | `Partial` | 0.5 | لم يُثبت التشغيل داخل Tampermonkey حقيقي | الحزمة مبنية و155 اختبار jsdom ناجحة |
| سجل محوّلات YAML | `Partial` | 0.5 | لا اختبار مع مزوّد حقيقي | `adapters/generic.yaml` و`adapters/mock.yaml` ملتزمان |
| واجهة الويب ومسارات الصفحات | `Partial` | 0.5 | تفاعلات مشروطة بمزوّد فعليّ؛ `apps/web` هيكل جزئي غير موصول | 8 صفحات في `frontend/src/pages/`، 141 اختبار Vitest |
| العربية/الإنجليزية/الفارسية و RTL | `Partial` | 0.5 | لا مقارنة بكسل ولا مقاسات شاشة متعددة | 7+7+2 لقطة ملتزمة، 29 فحص جرد، 37 فحص i18n |
| رحلات Playwright | `Partial` | 0.5 | **الرحلة 11 تفشل في المشروعين على هذا الرأس** | 88 مُجمَّعة، 86 خضراء، 2 حمراوان (§8.1) |
| فريق برمجي كامل | `Partial` | 0.5 | `git worktree` لكل مهمة و`gh pr create --draft` والدمج بموافقة بشرية غير منفَّذة | `grep -c "gh pr create" orchestrator/*.py backend/app/orchestrator/*.py` = 0 |
| توزيع/نشر production | `Not started` | 1.0 | TLS/registry/نسخ احتياطي مُجرَّب غير مسلَّمة | `docs/DEPLOYMENT.md §5.1` يعدّها ❌ صراحة |
| Desktop/Electron | `Not started` | 1.0 | لا `electron` في `package.json` (0 مطابقة) | `npm run desktop` المطلوب في DoD P2 غير موجود |
| MCP + schedules/knowledge | `Not started` | 1.0 | لا حزم `memory`/`knowledge`/`mcp`/`schedules` | `knowledge_search` يعيد `not configured` |

**13 صفًّا غير مكتمل = 10 × 0.5 + 3 × 0.0 = 8.0 نقطة**، أي 8 ÷ 33 = 24% — وهو الرقم المعلن.

---

## 5. منظور القبول الرسمي (المنظور الثاني) ولماذا هو أعلى

`docs/ACCEPTANCE.md` §2 (19 صَفًّا) + §3 (8 رحلات) = **27 صَفًّا**: 25 `Complete`، 1 `Partially Complete` (محوّلات LangGraph/AutoGen الاختيارية)، 1 `Deferred (SPEC §2.2)`.

- **94%** = (25 + 0.5) / 27.
- **98%** = (25 + 0.5) / 26 باستثناء صَف `Deferred` لأنها خارج MVP نصًا (`docs/SPEC.md` §2.2 / §5.3).

### 5.1 نقطة الاختلاف الكبرى — حُسمت بالأدلة لا بالترجيح

| البند | `docs/ACCEPTANCE.md` | `docs/IMPLEMENTATION_STATUS.md` | الدليل عند رأس القياس | الحكم المعتمد |
|---|---|---|---|---|
| §6 P3 «فريق متعدد العاملين وصفر-لمس» | `Complete` | `Partial` | `orchestrator/engine.py` ينفّذ DAG وإعادة المحاولة وإعادة التخطيط وقرار المراجع داخل العملية؛ `backend/app/orchestrator/{dag,scheduler,qa}.py` و`apps/backend/app/workflows/` (13 وحدة) مُختبَرة بـ150 اختبارًا؛ `POST/GET /api/missions` في `backend/app/api/routes_ops.py`. **لكن** البحث عن `worktree`/`gh pr create` في وحدات التنسيق يعطي **0** مطابقة تنفيذية (ذكر `worktree` في `backend/app/orchestrator/scheduler.py` تعليق وصفي فقط) | **`Partial`** — النواة مُسلَّمة ومُختبَرة؛ حلقة git/PR/الدمج غير مُنفَّذة |
| §5 P1 الجسر + المستخدم النصي | `Complete` | `Partial` | حراسة Origin/loopback والاقتران مُختبَرة (`tests/test_browser_bridge_app.py`)، ومشغّل WebSocket مستقل موجود في `integrations/browser_bridge/src/app.py`، و155 اختبار userscript ناجحة. **لكن** لا مستمع كخدمة نظام، و**الرحلة 11 تفشل في CI** (§8.1) | **`Partial`** |
| §8.1–8.3 الواجهة و i18n و RTL | `Complete` | `Partial` | `axe-core` صار اعتمادية تطوير (1 مطابقة في `package.json`)، ومهمة CI `a11y` مستقلة تُشغّل axe في Chromium حقيقي، ولقطات RTL/LTR ملتزمة (7 `ar` + 7 `en` + 2 `fa`). **ما يبقى:** لا مقارنة بكسل ولا مقاسات شاشة متعددة | **`Partial`** (أقرب إلى الاكتمال من اللقطة السابقة، لكن ليس `Complete`) |
| §6 P2 «MVP يعمل من بداية نظيفة» | الرحلات الثماني `Complete` | `Partial` | `docker compose up` **صار متاحًا ومُختبَرًا في CI**، لكن `npm run desktop` غير موجود (لا Electron)، والرحلة 11 حمراء | **`Partial`** |

**تصحيح مطلوب في `docs/ACCEPTANCE.md` نفسه:** هذا التقرير لا يعدّل مصفوفة القبول (§2/§3) لأنها المدخل الذي تحتسبه البوابة؛ لكن الجدول أعلاه يوثّق أن أربعة صفوف فيها أشد تسامحًا من جدول الحالة. من يملك `docs/ACCEPTANCE.md` عليه تخفيض حالة «فريق متعدد العاملين» إلى `Partial` على الأقل بعد فشل الرحلة 11.

### 5.2 تعارضات أخرى موثّقة في الوثائق (لا تُحتسب إنجازًا)

1. `docs/ACCEPTANCE.md` §5 يذكر `node tests/ci/check-ci-workflow.mjs` = **31 فحصًا**؛ التشغيل الفعلي عند رأس القياس = **50**. القسم §5.1 المُضاف في هذا الفرع يسجّل الأرقام الحقيقية، والسطر التاريخي مُبقى كما هو لتتبّع التغيّر.
2. `docs/SPEC_CONFORMANCE.md` يقول في جدول الفجوات: «لا يوجد endpoint لـ WebSocket بعد» و«الواجهة غير موجودة على `main` بعد» — **كلاهما منتهٍ عند رأس القياس**: `backend/app/main.py` يعرّف مسار WebSocket واحدًا (`@application.websocket("/ws/runs/{run_id}")`)، و`frontend/` مُسلَّم منذ #19/#21. الوثيقة تحتاج تحديثًا (لا تغيير في الأرقام الناتجة).
3. `docs/RUNBOOK.md` و`docs/DELIVERY.md` كانا snapshot أقدم يصف غياب `backend/`؛ `docs/DELIVERY.md` أُعيد بناؤه بالكامل في هذا الفرع، و`docs/RUNBOOK.md` ما زال يحمل أرقامًا تاريخية في §10 منه.

---

## 6. منظور المراحل الثمانية وفق DoD (المنظور الثالث، الأشد)

المقام = 8 مراحل `docs/SPEC.md` §6 (P0…P7)، والمِعيار: كل بنود DoD للمرحلة موثَّقة بالتشغيل («A phase is finished only when every DoD item has been verified by running it»).

| المرحلة | اسم المرحلة | الحالة | النقاط | الدليل/سبب التوقف |
|---|---|---|---|---|
| P0 | بحث المعماري | `Partial` | 0.5 | الوثائق السبع موجودة في `docs/` (منها `docs/SYSTEM_DESIGN.md`)، لكن شرط «تسجيل URL و commit SHA لكل مرجع» غير محقق: عدد عناوين `https?://` و**أنماط** `[0-9a-f]{40}` في `docs/ARCHITECTURE_RESEARCH.md` و`docs/SOURCE_CODE_REUSE_AUDIT.md` = **0** (أُعيد عدّهما في هذه الجلسة) |
| P1 | بنية جلسة المتصفح + هيكل التطبيق | `Partial` | 0.5 | `integrations/mock-provider/` **صار موجودًا** (`index.html`, `mock.js`, `mock.css`) والjavasript المزوّد الوهمي يخدم الحزمة، و155 اختبار userscript ناجحة؛ **لكن** لا تشغيل داخل Tampermonkey حقيقي ولا مستمع جسر كخدمة نظام ⇒ DoD «تستخدمه كل الاختبارات» لم يتحقق بالكامل |
| P2 | النواة (تُنهي MVP) | `Partial` | 0.5 | النواة مُسلَّمة ومغطاة بـ789 اختبار بايثون + 141 Vitest؛ و`docker compose up` **صار متاحًا ومُختبَرًا في CI**؛ **لكن** `npm run desktop` غير موجود (لا Electron)، والرحلة 11 حمراء ⇒ شرط «من بداية نظيفة» غير مستوفى بكامله |
| P3 | فريق البرمجيات والناقل و workforce | `Partial` | 0.5 | راجع §5.1: DAG + جدولة بلا تعارض + مطالبات ذرّية + بوابة مراجعة، كلها مُختبَرة داخل العملية؛ **لا** `git worktree` ولا draft PR ولا دمج بموافقة بشرية (0 مطابقة) |
| P4 | محرك سير العمل و Studio | `Partial` | 0.5 | **تغيّر عن اللقطة السابقة:** `apps/backend/app/workflows/` (13 وحدة) و`docs/WORKFLOWS.md` و150 اختبارًا مسلَّمة ومُصدرة في `run_qa_checks` (PR #53). **الناقص لاستيفاء DoD:** Studio/المحرر البصري و`packages/contracts` غير موجودين (`packages/` غير موجود) |
| P5 | التنفيذ المحاصر + مساحة العمل | `Blocked` | 0.0 | `docs/SPEC.md` §6 P5 ينص: «إذا كان Docker غير متاح، أبلغ المرحلة كـ blocked؛ لا تزوّرها». لا sandbox بعزل حدود CPU/ذاكرة/شبكة في الشجرة؛ الكومة الحاوية **محلية وليست عزلًا** |
| P6 | الذاكرة/المعرفة/MCP/الجدولة/الرصد | `Not started` | 0.0 | لا حزم `memory`/`knowledge`/`mcp`/`schedules` تحت `backend/app/`؛ `knowledge_search` يعيد `not configured` عمدًا |
| P7 | محوّلات اختيارية + تحصين + تغليف | `Partial` | 0.5 | مراجعة الأمان ووثائق النشر الموثوق (`docs/DEPLOYMENT.md §5`) مُسلَّمتان؛ لا محوّلات CrewAI/AutoGen/Agno/CAMEL، لا Electron موقّع، لا OpenTelemetry |

**المجموع:** `Complete` = 0 · `Partial` = 6 (P0، P1، P2، P3، P4، P7) · `Not started` = 1 (P6) · `Blocked` = 1 (P5) ⇒ 6 × 0.5 = **3.0 من 8 = 37.5% ≈ 38%**.

هذا هو الحد الأدنى الصادق للنسبة إذا كان المقياس «اكتمال المنتج لكل مراحل المواصفة». الفارق عن منظور الشرائح (76%) ليس تناقضًا: الشرائح تقيس وجود كل قطعة، والمراحل تقيس DoD الكامل، والمراحل 4–7 غير موصولة أصلًا (Studio، sandbox، الذاكرة، التغليف).

## 7. الأعمال المتبقية ونسبتها وتوزيعها

**المتبقي = 24% من المشروع** (8 نقاط من 33 في المنظور المعتمد). توزيعها بمجموع نقاطها (لا بعدد المهام)، مرتبة بالوزن، ومطابقة صفًّا بصفّ لجدول §4.2:

| # | الرقاقة المتبقية | النقاط | % من المتبقي | الحالة | سبب التوقف (`blocked` / `pending`) | مرجع |
|---|---|---|---|---|---|---|
| 1 | النشر production: TLS + secret manager + نسخ احتياطي مُجرَّب + down-migration على PostgreSQL | 1.0 | 12.5% | `pending` | الكومة المحلية مُسلَّمة ومُختبَرة، والـ**نشر** غير منفَّذ؛ يحتاج قرار بيئة/حساب من المالك | `docs/DEPLOYMENT.md §5` |
| 2 | Desktop/Electron shell | 1.0 | 12.5% | `pending` | لا `electron` في `package.json`؛ يفتح أيضًا `npm run desktop` في DoD P2 | `docs/SPEC.md §4.1` |
| 3 | MCP + schedules + knowledge/memory (طور P6) | 1.0 | 12.5% | `pending` | لا حزم مقابلة تحت `backend/app/`؛ `knowledge_search` يعيد `not configured` | `docs/SPEC.md §6 P6` |
| 4 | حلقة الفريق: `git worktree` ← draft PR ← مراجعة ← دمج بموافقة بشرية | 0.5 | 6.25% | `pending` | المحرك والجدولة مُختبَران، لكن `gh pr create`/`worktree` = 0 مطابقة تنفيذية | `orchestrator/engine.py` |
| 5 | ناقل أحداث متعدد النسخ + توسّع/استعادة | 0.5 | 6.25% | `pending` | لا Redis/ناقل خارجي؛ fan-out داخل العملية فقط | `backend/app/events/bus.py` |
| 6 | مزوّد حيّ واحد على الأقل (OpenAI-compatible/Ollama) باختبار مسجَّل | 0.5 | 6.25% | `blocked` | يتطلب حساب مزوّد/قرار اعتماد من المالك (`docs/SPEC.md §1.3`)؛ `OpenAICompatibleConnection` مُنشئ حتمي فقط | `backend/app/connections/` |
| 7 | تشغيل المشغّل الجسري كخدمة نظام + إثبات داخل Tampermonkey | 0.5 | 6.25% | `pending` | لا وحدة systemd ولا رحلة على متصفح حقيقي مع Tampermonkey | `integrations/browser_bridge/src/app.py` |
| 8 | محوّل YAML مع مزوّد حقيقي (لا mock) | 0.5 | 6.25% | `blocked` | يعتمد على مزوّد خارجي حقيقي (البند 6) | `integrations/userscript/adapters/` |
| 9 | رحلات Playwright خضراء بالكامل | 0.5 | 6.25% | **`blocked` — أحمر الآن** | الرحلة 11 تفشل في المشروعين؛ PR #74 مفتوح يعالجها ولم يُدمج | `tests/e2e/spec_connections_journey.spec.ts` |
| 10 | بقايا تفاعلات الواجهة المشروطة بمزوّد حيّ + وصل `apps/web` | 0.5 | 6.25% | `pending` | الشاشات الثمانية موجودة؛ التفعيل النهائي يتوقف على البندين 6 و7 | `frontend/src/pages/` |
| 11 | تكافؤ PostgreSQL في الإنتاج (ترقية على بيانات فعلية + `downgrade -1`) | 0.5 | 6.25% | `blocked` | يتطلب قاعدة إنتاجية؛ والاختبار الحالي يُتخطّى محليًا بلا `NEXUS_TEST_POSTGRES_URL` | `tests/test_postgres_parity.py` |
| 12 | i18n/RTL: مقارنة بكسل ومقاسات شاشة متعددة | 0.5 | 6.25% | `pending` | 29 فحص جرد و37 فحص i18n ناجحة؛ لا مقارنة بصرية | `tests/a11y/` |
| 13 | سجل محوّلات YAML مستقل عن الجسر | 0.5 | 6.25% | `pending` | الملفان `generic.yaml`/`mock.yaml` موجودان؛ لا سجل متعدد المزوّدين | `integrations/userscript/adapters/` |
| **المجموع** | | **8.0** | **100%** (مقرَّب لكل سطر على حدة) | | | |

**مهم — «متبقٍّ» ≠ «مفتوح»:** الطابور الآن **6 طلبات فقط** (§3.3)، منها **2 مستبدَلان/بلا نطاق** (#71 بلا ملفات، #72 تكرار لهذه المهمة) و**2 متعارضان** (#44، #52). فإغلاق الطابور عمل صيانة تنسيقي لا يغيّر نسبة الإكمال: الرقاقات الحقيقية 13 بندًا أعلاه.

**أسباب التوقف بالمفهوم المطلوب:**

- **`blocked` (4 رقاقات):** مزوّد حيّ (حساب/ترخيص)، محوّل YAML حقيقي (تابع له)، رحلات Playwright (**حمراء الآن** لا مجرد غير مقيسة)، وتكافؤ PostgreSQL الإنتاجي. وعلى مستوى GitHub: #44 و#52 بتعارض دمج `CONFLICTING`.
- **`pending` (9 رقاقات):** لا عارض خارجي؛ تنتظر تخصيص عامل أو قرار مالك. **ولا واحد من البنود الأربعة `blocked` مسجَّل `blocked` في `docs/ORCHESTRATION.md`** — وهذا فجوة تنسيق مسجَّلة في §10 البند 2.

## 8. الأدلة التشغيلية: الأوامر التي شُغّلت فعلًا عند رأس القياس

جميعها نُفِّذت في هذه الجلسة على `bc299a42…` (+ تعديلات هذا الفرع)، بالبيئة: Linux x86_64 · Python 3.11.2 (`.venv` من `pip install -e ".[test]"`) · Node v22.22.3 · npm 10.9.8. **لا Docker ولا متصفحات Playwright** في هذه الساندبوكس (تنزيل Chromium يفشل).

| البوابة | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجَودة الكاملة | `bash scripts/check.sh` | **`CHECK PASSED`** (بعد إصلاح §8.1) |
| تنسيق/أنماط بايثون | `ruff check orchestrator backend integrations apps/backend tests`؛ `ruff format --check …` | `All checks passed!`؛ `127 files already formatted` |
| الأنواع الصارمة | `mypy orchestrator backend integrations apps/backend/app` | `Success: no issues found in 76 source files` |
| حزمة الاختبار الرئيسية | نفس أهداف `check.sh` | **789 passed، 11 skipped، 4 xfailed** في 77.82s |
| اختبارات الواجهة | `npx vitest run` | **141 passed / 14 ملفًا** |
| أنواع TypeScript | `npx tsc --noEmit` | exit 0 بلا مخرجات |
| بناء الإنتاج | `npm run build` | نجاح: JS 220.95 kB (gzip 69.80)، CSS 5.14 kB |
| اختبارات userscript | `npm run test:userscript` | **155 passed / 9 ملفات** |
| بوابات الوثائق | `node tests/ci/check-delivery-docs.mjs` · `check-required-docs.mjs` · `check-progress-report.mjs` | **54 / 53 / 107** فحصًا، صفر إخفاق |
| مدقّقات أخرى | `node tests/ci/check-ci-workflow.mjs` · `check-a11y-snapshots.mjs` · `check-i18n-gate.mjs` | **50 / 29 / 37** فحصًا، صفر إخفاق |
| E2E مجموعة | `npx playwright test --list` | **88 tests in 8 files** (44 حالة × مشروعان) |
| E2E محليًا | `npx playwright test` | **لم يُشغَّل**: تنزيل Chromium يفشل في الساندبوكس (شبكة محظورة). لا يُدَّعى بها كنتيجة محلية |
| الحاويات محليًا | `docker compose config` | **لم يُنفَّذ**: لا Docker في الساندبوكس؛ الدليل من مهمة `containers` في CI |

### 8.1 أسباب التخطي — تُسجَّل ولا تُخفى

| السبب | العدد | النص الحرفي |
|---|---|---|
| `NEXUS_TEST_POSTGRES_URL` غير مضبوط | 8 | `… is not set; no PostgreSQL server to verify the schema parity against (recorded skip, not a pass)…` |
| الحزمة `[postgres]` غير مثبتة في هذه البيئة | 1 | `'NEXUS_TEST_POSTGRES_URL' is set but the asyncpg driver is missing: install the postgres extra…` |
| لا خلفية حيّة لفحص الصلاحية | 1 | `tests/test_spec_conformance.py:1040: NEXUS_BASE_URL is not set; no live backend to probe (recorded skip).` |

**الـ4 `xfailed`** هي حالات معروفة مسبقًا في `apps/backend/tests` وسلوكها متوقَّع ومُوثَّق في الشجرة كـ`xfail` صريح؛ ليست نجاحًا ولا إخفاقًا، ولا تُحتسب في أي نسبة.

### 8.2 حالة CI على رأس القياس — وظيفتان حمراوان (تُفحص من GitHub، لا تُفترض)

`gh run view 46590711183 --json jobs` على push إلى `main` عند `bc299a4` يعطي سبع وظائف: **5 `success`** (`TypeScript checks`، `Validate CI workflow`، `Containers`، `Accessibility + RTL/LTR screenshots`، `QA checks`) و**2 `failure`**:

**(أ) `Check script (quality gate)` — حمراء بسببين، وكلاهما أُصلح في هذا الفرع.**

أُعيد إنتاج العطل محليًا بلا تخمين:

```
FAILED tests/test_openapi.py::test_exported_openapi_matches_live_app
AssertionError: backend/openapi.json is out of sync with backend/app/main.py; re-run scripts/export_openapi.py
```

`backend/openapi.json` الملتزم كان أقدم من الكود: `description` ناقص على `/api/agents` و`/api/conversations/{conversation_id}/messages`، و`operationId` قديم `send_message_…` بدل `send_chat_message_…`، و`tags: [runs, conversations]` بدل `[conversations, chat]`، و`summary: Send Message` بدل `Send Chat Message`. أُعيد التوليد بـ`python scripts/export_openapi.py` (**49 مسارًا**) ونُسخ إلى `docs/openapi.json`، فصار اختبار التطابق يمرّ.

**السبب الثاني — كشفه CI بعد إصلاح الأول:** `ModuleNotFoundError: No module named 'psycopg'` في `apps/backend/tests/test_claims.py` (20 اختبارًا). الخطأ **موجود على `bc299a4` أيضًا** لكنه كان مطمورًا تحت إخفاق العقد. السبب: حزمة `postgres` في `pyproject.toml` كانت `asyncpg` وحده، بينما SQLAlchemy 2.1 يحل `postgresql://` إلى **`psycopg` v3** (تحقق مباشر: `create_engine("postgresql://…").dialect.import_dbapi().__name__` → `psycopg`)، و`apps/backend/migrations/env.py` يعيد كتابة الرابط إلى `postgresql+psycopg://`. أُضيف `psycopg[binary]` إلى الحزمة. **لماذا لم يظهر محليًا:** بدون `NEXUS_TEST_POSTGRES_URL` يستخدم `apps/backend/tests/conftest.py` SQLite فلا يُحمَّل أي سائق — لذلك فُحص الإصلاح بمسارين: تشغيل `apps/backend/tests/test_claims.py` على SQLite (**20 نجحت**)، وتشغيله مع `NEXUS_TEST_POSTGRES_URL` مضبوطًا لإثبات اختفاء `ModuleNotFoundError` ووصول الاستيراد إلى `psycopg.Connection`. بعد الإصلاحين: `CHECK PASSED`.

**(ب) `E2E (local frontend + backend)` — حمراء بعيب منتج في الرحلة 11. لم تُصلح (خارج نطاق هذه المهمة).**

من `annotations` الـjob (id `142448093396`) — الفشل الوحيد في تلك المهمة هو الرحلة 11 في المشروعين:

```
tests/e2e/spec_connections_journey.spec.ts:106
1) [chromium] … 2) [mobile-chrome] › Journey 11 — Connection Manager
Error: exactly one new device must be paired
  expect(received).toBe(expected) // Object.is equality
```

أي أن **88** اختبارًا مجمَّعًا ⇒ **86** خضراء و**2** حمراوان. PR #74 (`AATM-dabc8565`) مفتوح ويعالج هذا العيب تحديدًا، ولم يُدمج عند كتابة هذا التقرير. **لا تُصلح هذه الوثيقة العيب**، ولا يجوز قراءة «88 اختبارًا» كأنها كلها خضراء.

### 8.3 القياس على فيديو/لقطة الشاشة — ما لا يوجد

لا لقطات شاشة جديدة ولا فيديو Playwright في هذا الفرع: البيئة لا تشغّل متصفحًا. اللقطات الملتزمة الوحيدة هي `docs/screenshots/a11y/` (7 `ar` + 7 `en` + 2 `fa`) وهي **أساس مقارنة** لا دليل تشغيل لهذه الجلسة.

---

## 9. حدود التقرير وما لا يدّعيه

1. لا يدّعي أن 76% «وقت متبقٍ» أو مؤشر موعد تسليم؛ هي تغطية شرائح مرجَّحة لا خط زمني.
2. **لا يدّعي خضرة كاملة لخط CI.** على رأس القياس وظيفتان حمراوان، إحداهما ما زالت حمراء بعد هذا الفرع (§8.2). أي قراءة تجعل هذا التقرير «شهادة خضرة» قراءة خاطئة.
3. لا يدّعي تشغيل رحلة متصفح حقيقية ولا اتصال مزوّد حيّ ولا نشرًا إنتاجيًا — لا دليل على أي منها في هذا الفرع؛ الدليل الوحيد هو لوج GitHub لِـ`86/88` في مهمة `e2e`، وهو دليل على وجود عيب لا على نجاح.
4. لا يعالج الثغرات في `npm audit` ولا يقدّرها؛ `npm ci` أبلغ `found 0 vulnerabilities` عند هذه الجلسة، وهذا **ناتج أمر** لا تقييم أمني، ومراجعة `docs/security/REVIEW.md` تبقى المرجح.
5. لا يحتوي أسرارًا ولا قيمًا حيّة: لم تُنقل أي قيمة من متغيرات بيئة CI، ولا مفاتيح، ولا ملفات `.env`، ولا مسارات قواعد بيانات شخصية؛ الأسماء تُذكر كأسماء فقط.
6. لا يعدّل مصفوفة القبول `docs/ACCEPTANCE.md §2/§3` ولا سجل المهام `docs/ORCHESTRATION.md §5.1`؛ يقيسهما فقط ويوثّق التناقضات. تغييرهما قرار المنسّق (§10).
7. الأرقام المأخوذة من GitHub (طلبات السحب، حالات الفحص، الشروح `annotations`) مُستخرجة بـ`gh pr list --state all`، `gh pr view --json files,mergeCommit`، `gh run view --json jobs`، و`gh api …/check-runs/<id>/annotations`. **سجلات CI الخام غير قابلة للتنزيل** من هذه البيئة (`results-receiver.actions.githubusercontent.com` خارج الشبكة المسموحة)، لذا أسباب الفشل مأخوذة من الشروح لا من نص السجل الكامل.
8. المقام (33) يتغيّر إذا فُصل أو دُمج صف في `docs/IMPLEMENTATION_STATUS.md`؛ لذلك تُقارَن النسب بعد ذكر المقام لا قبله.

---

## 10. الأعمال التالية الموصى بها (مرتبة بالعائد)

1. **إصلاح الرحلة 11 (أعلى عائد):** دمج PR #74 أو إصلاح مستقل؛ ما دام `e2e` أحمر فكل وصف للرحلات ناقص، ولا يصح ترقية صف «رحلات Playwright» إلى `Complete`.
2. **تصحيح `docs/ORCHESTRATION.md` §5.1 (بلا كود، يكشف الطابور):** السجل يغطي 3 من 45 عملًا مدمجًا؛ يلزم إضافة السجلات الناقصة وتصحيح حالاتها وتسجيل `blocked` للبنود الأربعة في §7. **هذا الملف مملوك لعقد سجل المهام ولا يُعدَّل من مهمة توثيق التسليم.**
3. **حسم تكرار الطلب:** #72 يعدّل نفس ملفات هذه المهمة؛ اختر نسخة واحدة. و#71 بلا ملفات ⇒ إغلاقه.
4. **فضّ تعارض #44 و#52** أو إغلاقهما مع تحويل بنودهما إلى مهام على `main` الحالي.
5. **حلقة الفريق الكاملة (0.5 نقطة):** `git worktree` لكل مهمة + `gh pr create --draft` + بوابة دمج بموافقة بشرية، مع إبقاء `_default_worker` خلف واجهة قابلة للحقن.
6. **P6 (3.0 نقاط في منظور المراحل):** الذاكرة/المعرفة/MCP/الجدولة — أكبر رقاقة واحدة متبقية في المواصفة.
7. **النشر الإنتاجي (1.0 نقطة):** TLS، مدير أسرار، نسخ احتياطي/استعادة مُجرَّبان، و`downgrade -1` على PostgreSQL؛ يحتاج قرار بيئة من المالك.

**ما لا يرفع النسبة:** تحديث أي وثيقة أخرى لا يحرّك رقمًا واحدًا ما لم يتغيّر صف حالة بدليل تنفيذي. البند 2 وحده لا يغيّر النسبة؛ البند 1 يُصلح `blocked` فقط. الوصول إلى 90% يحتاج البنود 5–7 معًا، أي شهور عمل لا أسابيع.

---

## 11. الحقائق الآلية (يعيد `tests/ci/check-progress-report.mjs` حسابها ومطابقتها)

```facts
measurement_head=bc299a42db4240c4a43e2cc0f31e663dc51713dc
ledger_total=18
ledger_ready=16
ledger_in_progress=1
ledger_done=1
ledger_blocked=0
ledger_failed=0
ledger_done_pct=6
ledger_done_corrected=3
ledger_done_corrected_pct=17
prs_total=51
prs_merged=45
prs_open=6
prs_merged_pct=88
prs_open_pct=12
superseded_open_prs=1
superseded_open_prs_pct=17
conflicting_open_prs=2
slices_rows=33
slices_complete=20
slices_partial=10
slices_not_started=3
slices_blocked=0
slices_weighted_points=25
slices_weighted_pct=76
remaining_points=8
remaining_pct=24
acceptance_rows=27
acceptance_complete=25
acceptance_partial=1
acceptance_deferred=1
acceptance_weighted_pct=94
phase_rows=8
phase_complete=0
phase_partial=6
phase_not_started=1
phase_blocked=1
phase_weighted_pct=38
tests_python_passed=789
tests_python_skipped=11
tests_vitest=141
tests_e2e_ci=88
ci_jobs_green=7
```

**قراءة الكتلة:** `ledger_*` من `docs/ORCHESTRATION.md §5.1`؛ `prs_*` من `gh pr list`؛ `slices_*` من جدولَي `docs/IMPLEMENTATION_STATUS.md`؛ `acceptance_*` من `docs/ACCEPTANCE.md §2/§3`؛ `phase_*` من جدول §6 أعلاه؛ `tests_*` من §8. **`ci_jobs_green = 7` هو عدد الوظائف التي يعرّفها `.github/workflows/ci.yml` لا عدد الوظائف الخضراء**: الوظائف الخضراء فعليًا **5 من 7** على رأس القياس (§8.2)، والاسم موروث من بوابة قائمة؛ لا يُقرأ كادعاء خضرة.


## 12. المسارات المُسلَّمة المشار إليها (وُجودها متحقَّق آليًا)

| المسار | الجهة المُسلِّمة |
|---|---|
| `orchestrator/manifest.py` | #18 |
| `orchestrator/engine.py` | #21 |
| `tests/orchestrator/test_manifest.py` | #18 |
| `backend/app/main.py` | #21 |
| `backend/app/api/routes_ops.py` | #21 |
| `backend/app/api/routes_runs.py` | #21 |
| `backend/app/api/routes_auth.py` | #21 |
| `backend/app/api/routes_agents.py` | #21 |
| `backend/app/api/routes_connections.py` | #21 |
| `backend/app/api/routes_conformance.py` | #21 |
| `backend/app/api/deps.py` | #21 |
| `backend/app/core/security.py` | #21 |
| `backend/app/core/db.py` | #21 |
| `backend/app/events/bus.py` | #21 |
| `backend/app/runtimes/native_react.py` | #21 |
| `backend/app/tools/gateway.py` | #21 |
| `backend/app/services/event_service.py` | #21 |
| `backend/app/connections/providers.py` | #21 |
| `backend/app/connections/base.py` | #21 |
| `backend/alembic/versions/0001_initial_schema.py` | #21 |
| `integrations/browser_bridge/service.py` | #21 |
| `integrations/browser_bridge/protocol.py` | #21 |
| `integrations/browser_bridge/adapters.py` | #21 |
| `integrations/userscript/nexus_bridge.user.js` | #21 |
| `frontend/src/api/client.ts` | #19 |
| `frontend/src/i18n/translations.ts` | #21 |
| `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` | #21 |
| `frontend/src/pages/Chat.tsx` | #21 |
| `frontend/src/pages/Agents.tsx` | #21 |
| `frontend/src/pages/Runs.tsx` | #21 |
| `frontend/src/pages/Approvals.tsx` | #21 |
| `frontend/src/pages/Connections.tsx` | #21 |
| `frontend/src/pages/FirstRun.tsx` | #21 |
| `tests/acceptance/test_full_flow.py` | #21 |
| `tests/test_spec_conformance.py` | #10 |
| `tests/e2e/spec_journeys.spec.ts` | #12 |
| `tests/e2e/spec_chat_journey.spec.ts` | AATM-5b8d7a5f (الرحلة 9) |
| `tests/e2e/spec_agents_journey.spec.ts` | AATM-5b8d7a5f (الرحلة 10) |
| `tests/e2e/spec_connections_journey.spec.ts` | AATM-5b8d7a5f (الرحلة 11) |
| `tests/e2e/spec_runs_journey.spec.ts` | AATM-5b8d7a5f (الرحلة 12) |
| `tests/e2e/support/journeys.ts` | AATM-5b8d7a5f (مكتبة مساعدات الرحلات) |
| `tests/test_e2e_journey_contract.py` | AATM-5b8d7a5f (بوابة عقد ثابتة) |
| `scripts/check.sh` | #21 (وحُدِّث في AATM-5b8d7a5f بإضافة بوابة عقد الرحلات) |
| `.github/workflows/ci.yml` | #12 (وحُدِّث في #20/#21/#22) |
| `docs/SPEC.md` | المواصفة المرجعية |
| `docs/ACCEPTANCE.md` | #21 |
| `docs/IMPLEMENTATION_STATUS.md` | #22 |
| `docs/ORCHESTRATION.md` | #18 |
| `docs/DEVELOPMENT_LOG.md` | #22 |
| `docs/SPEC_CONFORMANCE.md` | #10 |
| `docs/DEPLOYMENT.md` | #22 |
| `docs/INSTALL.md` | #22 |
| `docs/DEVELOPMENT.md` | #22 |
| `docs/UI_GUIDE.md` | #22 |
| `docs/API.md` | #21 |
| `docs/PROTOCOL.md` | #23 |
| `docs/ADAPTERS.md` | #23 |
| `docs/SYSTEM_DESIGN.md` | #23 |
| `docs/TECHNICAL_DECISIONS.md` | #23 |
| `docs/DEPENDENCY_AUDIT.md` | #23 |
| `docs/SOURCE_CODE_REUSE_AUDIT.md` | #23 |
| `docs/ARCHITECTURE_RESEARCH.md` | #23 |
| `docs/security/REVIEW.md` | #22 |
| `docs/security/SECURITY.md` | #22 |
| `docs/RUNBOOK.md` | #20 |
| `docs/DELIVERY.md` | #20 |
| `tests/ci/check-required-docs.mjs` | #22 |
| `tests/ci/check-delivery-docs.mjs` | #20 |
| `tests/ci/check-ci-workflow.mjs` | #12 (وحُدِّث في #20/#22) |
| `playwright.config.ts` | #21 |
| `docs/PROGRESS_REPORT.md` | هذه المهمة |
| `tests/ci/check-progress-report.mjs` | هذه المهمة |

### 12.1 ما تضيفه هذه المهمة (ولا يدخل في النسبة أعلاه)

هذه المهمة تضيف وثيقة القياس نفسها وبوابتها الآلية `tests/ci/check-progress-report.mjs` (107 فحصًا عند رأس هذا الطلب)، موصولة بخطوة في وظيفة `validate` في `.github/workflows/ci.yml`، مع فحصَين إضافيين في `tests/ci/check-ci-workflow.mjs` يثبتان أن البوابة موصولة بالوظيفة التي تُشغَّل دائمًا (فترتفع من 32 فحصًا إلى 34). الغرض منع انحراف التقرير عن جداول الحالة: إن تغيّر سطر في `docs/IMPLEMENTATION_STATUS.md` أو سجل مهمة في `docs/ORCHESTRATION.md` دون تحديث التقرير، تفشل البوابة. **هذه إضافة أدوات بوابة، لا شريحة منتج، لذلك لم تُحتسب في نسبة الـ 72%** — النسبة تقيس شرائح `docs/SPEC.md` كما هي معرفة في جداول الحالة، والادعاء بخلاف ذلك سيكون تضخيمًا بلا دليل.

---

## 12.2 إضافة بوابات على الرأس الحالي (`AATM-de3c75f2`، 2026-11-30)

هذا القسم إضافة موثّقة، **لا يعيد احتساب** أي رقم من أرقام هذا التقرير. رأس القياس أعلاه (`5f5dd609…`) يبقى رأس القياس؛ ما يأتي أدناه تصحيح للحقل التقني «أين تُفحص لقطات RTL/axe؟» الذي كان مفتوحًا في §7 البند 6.

| ما كان مفتوحًا في §7 البند 6 | ما صار عليه الحال |
|---|---|
| «فحص axe ولقطات RTL يتطلبان متصفحًا داخل البوابة» ولم تكن هناك مهمة مخصصة | `.github/workflows/ci.yml` فيه الآن مهمة `a11y` مستقلة: `npm ci` ← `node tests/ci/check-a11y-snapshots.mjs` ← `npx playwright install --with-deps chromium` ← `npm run test:a11y` ← رفع `a11y-rtl-screenshots`. أُزيل تشغيل الحزمة من مهمة `e2e` كي يُفشل العيب مهمة باسمه. |
| جرد اللقطات غير مفحوص بلا متصفح | `tests/ci/check-a11y-snapshots.mjs` (Node فقط، 29 فحصًا) في مهمة `validate` الدائمة: وجود كل لقطة، PNG صالح `1280×800`، لا ملف يتيم، تغطية كل `MAIN_PAGES`، وربط السويت بالملف المشترك. |
| لا دليل على أن البوابة تفشل فعلًا | `frontend/src/__tests__/a11y-snapshot-gate.test.ts`: 5 اختبارات تشغّل المدقق الحقيقي على نسخة مؤقتة وتثبت فشله عند لقطة مفقودة / ملف يتيم / PNG تالف / صفحة جديدة بلا لقطتين. |
| `docs/SPEC.md` §11 كان قائمة رغبات بلا حالة | §11 أُعيد بناؤه: جدول لكل وثيقة بحالتها ومحتواها **والفحص الآلي الذي يفرضها**، §11.1 لأدلة RTL/LTR، ومخرَج OpenAPI معلن `Not started`. `tests/ci/check-required-docs.mjs` يفحص الجدول نفسه (53 فحصًا). |

**ما لم يُتحقَّق منه هنا، صريحًا:** حزمة `tests/a11y/` **لم تُشغّل** في جلسة الإضافة لأن بيئة التسليم بلا متصفح (`npx playwright install chromium` فشل بـ `ECONNRESET` من `cdn.playwright.dev`، والحزم لا توفّر Chromium). الدليل الحي على axe/RTL يأتي من مهمة CI `a11y` على رأس الـ PR، لا من هذه الجلسة. لذلك **لا** يُرفع البند 6 في §7 من `blocked` جزئي إلى منجَز، ولا تُحتسب أي نقطة إضافية: 72% تبقى كما هي عند رأس القياس.

---

## مرفق — مصفوفة تتبّع الأرقام

| الرقم | كيف أُعيد حسابه | المرجع |
|---|---|---|
| 30، 17، 9، 4، 0 | عدّ صفوف جدولي §1 و§2 وتصنيف الحالة في العمود الثاني | `docs/IMPLEMENTATION_STATUS.md` |
| 21.5، 72%، 8.5، 28% | 17×1.0 + 9×0.5، على 30؛ والمتبقي = 30 − 21.5 | الآلية أعلاه |
| 18، 16، 1، 1، 0، 0 | عدّ سجلات JSON في §5.1 وتكرارات `"status"` | `docs/ORCHESTRATION.md` §5.1 (وتأكيد §5.2 = 16) |
| 3، 17% | السجلات الـ3 التي طابقناها بطلبات مدمجة | §3.2 |
| 23، 8، 15، 35%، 65% | `gh pr list --state all` (الحالة MERGED مقابل OPEN) | §2، §3.3 |
| 12، 80% | تقاطع مسارات كل PR مفتوح مع `git ls-files` + تصنيف التخطيط المتروك | §3.3 |
| 3 | `mergeStateStatus=DIRTY` (#6) و`FAILURE` في `statusCheckRollup` (#16، #17) | §3.3 |
| 27، 25، 1، 1، 94% | عدّ صفوف `docs/ACCEPTANCE.md` §2 (19) + §3 (8) وحالاتها | §5 |
| 8، 0، 5، 2، 1، 31% | تقييم DoD الثماني في `docs/SPEC.md` §6 بالأدلة | §6 |
| 99، 1، 25، 32، 60، 36، 4 | تشغيل البوابات في هذه الجلسة (§8) ومطابقتها بـ `docs/ACCEPTANCE.md` §5 و`docs/DEVELOPMENT_LOG.md` | §8 |
| 80 | 18 اختبارًا × مشروعَي Playwright كما أبلغ عنها تشغيل CI `46493415219` | `tests/e2e/spec_journeys.spec.ts`، `tests/e2e/spec_*_journey.spec.ts`، `playwright.config.ts`، `docs/DEVELOPMENT_LOG.md` |
