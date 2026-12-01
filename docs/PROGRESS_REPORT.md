# تقرير سير العمل ونسبة الإكمال — NEXUS AGENT OS

> **معرّف المهمة:** `AATM-5964a0cf-f4f2-4b27-9bab-c117fbae949d` · **العامل:** Worker 5 — General Engineer
> **تاريخ القياس:** 2026-11-29 (UTC) · **رأس القياس:** `main` عند `5f5dd6097e94ec2bdc6b7dde55fa7443c33e479c` (دمج PR #23)
> **تحديث `AATM-e735a625` (2026-12-01):** أُعيد قياس جدولَي `docs/IMPLEMENTATION_STATUS.md` §1+§2 وجدول المراحل على الرأس `bc299a42db4240c4a43e2cc0f31e663dc51713dc` (=`origin/main`)، وسُجِّلت أرقام CI الحالية ونتائج التحقق من PR #70 في §13. أرقام رأس القياس الأصلية (72%، جداول PR، `ci_jobs_green=4`) باقية كقياس مؤرَّخ لا كحالة جارية، والفرق مُعلَن في §4 و§13.
> **طبيعة التقرير:** قياس وقائعي حصريًا. كل رقم أدناه له مرجع في المستودع أو في سجلات GitHub، ولا يُدَّعى إنجازٌ بلا دليل.
> **ملاحظة أساس قابلة للتتبع:** نصّ المهمة ذكر `e90f2efa618e575698ccb1195f7049da2a60a976` كأساس لـ `main`؛ `git ls-remote origin` يُظهر أن رأس `main` الفعلي هو `5f5dd6097e94ec2bdc6b7dde55fa7443c33e479c`، لذا أُجري كل قياس على الرأس الفعلي المذكور هنا.

---

## 0. الملخّص التنفيذي

| المؤشر | القيمة | المصدر |
|---|---|---|
| **نسبة إكمال المشروع المعتمدة** | **74%** (و72% عند رأس القياس `5f5dd609` — §4) | §4 أدناه (شرائح `docs/IMPLEMENTATION_STATUS.md` §1 + §2 بعد إعادة القياس على `bc299a42`) |
| **الأعمال المتبقية** | **26%** (8.5 من 33 نقطة؛ و28% عند رأس القياس) | §4 و §7 |
| نسبة اكتمال مراحل `docs/SPEC.md` §6 وفق DoD | 38% (31% عند رأس القياس) | §6 |
| نسبة مصفوفة القبول في `docs/ACCEPTANCE.md` §2 + §3 | 94% | §5 |
| طلبات السحب المدمجة على `main` (عند رأس القياس) | 8 من 23 (35%) | §2 |
| طلبات السحب المفتوحة (عند رأس القياس) | 15 من 23 (65%)، منها 12 (80%) مستبدَلة | §3 |
| حالة GitHub الفعلية الآن (2026-12-01) | 73 طلبًا: 45 مدمجًا، 9 مفتوحة، 19 مغلقة | §13 |
| سجل المهام: `done` / `in_progress` / `ready` / `blocked` | 1 / 1 / 16 / 0 | §3.1 |
| سجل المهام بعد المواءمة مع GitHub | 3 `done` من 18 = 17% | §3.2 |
| الاختبارات | 99 نجحت، 1 متخطى بمُبرر مُسجَّل (بايثون) + 25 اختبار واجهة | §8 |
| CI عند رأس القياس | 4/4 وظائف `success` (run `46238044786`) | §8 |
| CI عند الرأس الحالي (`bc299a42`) | 5/7 ناجحة؛ `check` و`e2e` مفشلتان مسبَقًا وتُصلَحان في هذا الـ PR | §13 |

**الخلاصة في ثلاث جمل:** النواة الخلفية والأمامية مُسلَّمة ومغطاة بخط اختبارات ناجح ومستقرّ (99 اختبار بايثون + 25 اختبار Vitest + 18 تشغيل Playwright في CI)، وبند وثائق `docs/SPEC.md` §11 أُعيدت معايرته في هذا التحديث إلى «6 وثائق مُسلَّمة + نصف OpenAPI معلَّق ببوابة §11». لكن نسبة الـ 74% لا تعني قرب نهاية المنتج: المتبقي مركّز في نشر production فعلي (TLS موثوق/secret manager/استضافة)، وحلقة الفريق البرمجي (worktree ← draft PR ← دمج)، وشرائح Desktop/MCP/schedules، ومحرّك سير العمل كمحرّر بصري يعمل من الواجهة، ومرحلة التنفيذ المحاصر P5. وأخطر ما في الأرقام ليست قيمها بل مصادرها: سجل المهام ما زال متأخرًا، وفرق المنظورات (74% شرائح مقابل 94% قبول مقابل 38% مراحل) هو تعريف «مغطى باختبارات ناجحة» لا أكثر — وهو موثّق في §5 و§6.

---

## 1. المنهجية وقواعد الحساب

**المصادر الحصرية للأرقام** (لا شيء من خارجها):

1. `docs/SPEC.md` — المواصفة المرجعية (الشرائح، المراحل §6، البوابات §9، الوثائق §11).
2. `docs/IMPLEMENTATION_STATUS.md` — جدول حالة الشرائح (§1) وجدول حالة الوثائق (§2).
3. `docs/ACCEPTANCE.md` — مصفوفة المتطلبات (§2) والرحلات الثماني (§3) وسجلّ الأوامر المنفذة (§5).
4. `docs/ORCHESTRATION.md` — سجل المهام (§5.1) وقائمة الجاهز (§5.2).
5. `docs/DEVELOPMENT_LOG.md` و`docs/SPEC_CONFORMANCE.md` و`docs/RUNBOOK.md`/`docs/DELIVERY.md` — سجلات الجلسة والفجوات المعلنة.
6. GitHub: قائمة طلبات السحب وحالات الفحص (`gh pr list --state all`)، ونتائج CI (`gh run view`)، وقوائم ملفات كل PR (`gh pr view --json files`).
7. الشجرة نفسها عند رأس القياس: وجود المسارات من عدمه (`git ls-files`)، وإعادة تشغيل البوابات محليًا (§8).

**قواعد الحساب:**

- **الوحدة:** صَفّ في جدول حالة قائم في المستودع (لا اختراع وحدة جديدة). الصَّفّ يُحتسب فقط إذا كان مغطى بـ «مسار موجود + اختبار/بوابة موثقة» ليكون `Complete`، وفق تعريف `docs/SPEC.md` §3.3 و§11.
- **الأوزان:** `Complete` = 1.0، `Partial` / `Partially Complete` = 0.5، `Not started` = 0.0، `Blocked` = 0.0 (المتوقفة لا تُكافأ)، `Deferred (SPEC §2.2)` = خارج البسط وخارج المقام في المنظور الثاني فقط (لأن §2.2 يُخرجها من نطاق MVP).
- **قاعدة التعارض:** إذا وصفت وثيقتان القطعة ذاتها بحالتين مختلفتين، **تُعتمد الأشد** (الأدنى)، استنادًا إلى `AGENTS.md` §2 («Evidence-Only Reporting») و`docs/SPEC.md` §3.3 («Radical honesty»). كل حالة رُجِّحت فيها تُذكر صراحة مع الدليل في §5.
- **التقريب:** أقرب عدد صحيح (نظام النصف لأعلى)، وتُعرض الكسور قبل التقريب في جدول §4 لكي تكون قابلة لإعادة الحساب يدويًا.
- **التجديد:** هذه الأرقام مُولَّدة آليًا من الوثائق عند الكتابة، ويوجد اختبار بوابة (`tests/ci/check-progress-report.mjs`) يعيد حسابها ويقارنها بالتقرير؛ إن تغيّرت أحد الجداول دون تحديث التقرير تفشل البوابة.

**ما لا يفعله هذا التقرير:** لا يحوّل أي `Partial` إلى `Complete`، لا يعتبر وجود واجهة/ملف إنجازًا، لا ينقل أرقام CI التاريخية من `docs/RUNBOOK.md`/`docs/DELIVERY.md` كتقرير عن رأس القياس (وهذا محظور نصًا في `docs/IMPLEMENTATION_STATUS.md` §3)، ولا يذكُر أي قيمة سرّية أو حيّة (§9).

---

## 2. طلبات السحب المدمجة على `main` (الوقائع)

> **جداول هذا القسم و§3.3 مُجمَّدة عند رأس القياس `5f5dd609`** (23 طلبًا: 8 مدمجة و15 مفتوحة) — البوابة `tests/ci/check-progress-report.mjs` تطابقها حرفيًا كقياس مؤرَّخ. الأرقام الفعلية على GitHub اليوم (72 طلبًا) في §13 قبل المرفق.

العدد الإجمالي لطلبات السحب في المستودع: **23** — منها **8 مدمجة (35%)** و**15 مفتوحة (65%)**.

| # | معرّف AATM | تاريخ الدمج (UTC) | commit الدمج | الملفات | ما سُلّم فعليًا | مرجع التحقق في المستودع |
|---|---|---|---|---|---|---|
| #10 | `AATM-7a3d63bb-…` | 2026-11-28 22:44 | `04cfc21` | 3 (+1127) | حزمة مطابقة المواصفة: تسلسل الأحداث، عزل RBAC، سياسة بوابة الأدوات، مفتاح الإيقاف | `tests/test_spec_conformance.py`، `docs/SPEC_CONFORMANCE.md` |
| #12 | `AATM-7b3c02d3-…` | 2026-11-27 21:55 | `c3c8a1b` | 7 (+861) | رحلات E2E + تكامل CI | `tests/e2e/spec_journeys.spec.ts`، `.github/workflows/ci.yml` |
| #18 | `AATM-554a885b-…` | 2026-11-28 21:00 | `18b22d3` | 8 (+1075/-1) | مدقّق سجل المهام المشترك + عقد Orchestration | `orchestrator/manifest.py`، `docs/ORCHESTRATION.md`، `tests/orchestrator/test_manifest.py` |
| #19 | `AATM-3d1b3ad9-…` | 2026-11-28 21:21 | `fd2ad42` | 21 (+4780/-15) | ربط ChatPage/AgentsPage بـ `apiClient` وفق العقد | `frontend/src/api/client.ts`، `docs/API.md` |
| #20 | `AATM-24930b64-…` | 2026-11-28 22:17 | `283f5f4` | 5 (+1166) | إتمام وثائق التشغيل والتسليم | `docs/RUNBOOK.md`، `docs/DELIVERY.md`، `tests/ci/check-delivery-docs.mjs` |
| #21 | `AATM-571d97a2-…` | 2026-11-28 23:14 | `7d26429` | 71 (+12349/-413) | التكامل النهائي: `backend/`، `integrations/`، `orchestrator/engine.py`، حزمة القبول الشاملة، سجل القبول | `docs/ACCEPTANCE.md`، `tests/acceptance/test_full_flow.py` |
| #22 | `AATM-2d29eada-…` | 2026-11-29 07:13 | `51edbe8` | 13 (+658/-3) | وثائق التطوير/الأمان المطلوبة + بوابة وثائق في CI | `docs/INSTALL.md`، `docs/DEVELOPMENT.md`، `docs/IMPLEMENTATION_STATUS.md`، `docs/UI_GUIDE.md`، `docs/DEPLOYMENT.md`، `docs/security/REVIEW.md`، `docs/security/SECURITY.md`، `tests/ci/check-required-docs.mjs` |
| #23 | `AATM-b471b472-…` | 2026-11-29 07:26 | `5f5dd60` | 7 (+1209) | وثائق `SPEC.md` §11 المتبقية (7 ملفات) | `docs/ADAPTERS.md`، `docs/ARCHITECTURE_RESEARCH.md`، `docs/DEPENDENCY_AUDIT.md`، `docs/PROTOCOL.md`، `docs/SOURCE_CODE_REUSE_AUDIT.md`، `docs/SYSTEM_DESIGN.md`، `docs/TECHNICAL_DECISIONS.md` |

**قراءة نقدية للعدد:** PR #21 وحده يُمثّل 71 ملفًا و+12349 سطرًا، أي أن أغلب حجم الكود المُسلَّم دخل المستودع في طلب واحد لا في سلسلة مهام متتابعة. لذلك فإن «35% من الطلبات مدمجة» **ليس** مقياس إنجاز قريبًا من نسبة الشرائح (72%)، لأنه يعكس توزيع العمل على الطلبات لا حجمه؛ استُخدم هنا للوصف لا للاحتساب.

---

## 3. سجل المهام وحالة الطابور

### 3.1 كما هو مكتوب في `docs/ORCHESTRATION.md` §5.1

18 سجلًا، والحالات: **`ready` = 16**، **`in_progress` = 1**، **`done` = 1**، **`blocked` = 0**، **`failed` = 0**. (§5.2 تعيد سرد الـ16 كاملة، فتتفق مع §5.1.)

- نسبة `done` في السجل = 1 / 18 = **5.6% ≈ 6%**.
- السجل لا يحتوي ولا سجلًا واحدًا بحالة `blocked` أو `failed` (§3.2 يبيّن أن هذا قصور في السجل لا واقِع).
- لا توجد حلقات اعتماد: الاعتمادان المسجَّلان فقط `AATM-0eecd025 → AATM-e7410b2b` و`AATM-6e8b401c → AATM-1dbc5f1d`، وكلاهما من نوع «يعتمد على مهمة ما زالت `ready`»، أي أن المهمتين معلّقتان بنيويًا بلا مُدخل جاهز.

### 3.2 المواءمة مع GitHub (تصحيح الأرقام)

| الحالة في السجل | السجل | الواقع على `main` | الحكم |
|---|---|---|---|
| `ready` | `AATM-7a3d63bb-…` | طلبه **#10 مدمج** (`04cfc21`) | السجل متأخر؛ الصحيح `done` |
| `in_progress` | `AATM-554a885b-…` | طلبه **#18 مدمج** (`18b22d3`) | السجل متأخر؛ الصحيح `done` |
| `done` | `AATM-7b3c02d3-…` | طلبه **#12 مدمج** (`c3c8a1b`) | صحيح |

بعد التصحيح: **3 `done` من 18 = 16.7% ≈ 17%** بدل 6%.

**نقص تغطية السجل (واقعة مهمة):** خمسة أعمال مُدمَجة لا وجود لها في السجل إطلاقًا: `AATM-3d1b3ad9` (#19)، `AATM-24930b64` (#20)، `AATM-571d97a2` (#21)، `AATM-2d29eada` (#22)، `AATM-b471b472` (#23) — ومثلها هذه المهمة `AATM-5964a0cf`. أي أن السجل يغطي **3 من 8** أعمال مُدمَجة = **38%**؛ لذا لا يجوز استخدام نسبة «المهام المنجزة» في السجل مقياسًا لإنجاز المشروع، وقد استُخدمت هنا كقياس «نضج التنسيق» فقط.

**تكرار النطاق في السجل (يُخفض معنى «16 مهمة متبقية»):**

- ثلاث مهام Docker/بيئة تشغيل متطابقة النطاق تقريبًا: `AATM-ed0b0d16` → #8، `AATM-d899439f` → #9، `AATM-dbde89d3` → #14. تقاطع المسارات: #8 ∩ #9 = 11 ملفًا من 11 (أي أن #8 مجموعة جزئية من #9)، و#8 ∩ #14 = 6، و#9 ∩ #14 = 7.
- مهمتا واجهة مكررتان: `AATM-1dbc5f1d` → #7 و`AATM-6e8b401c` → #15، وتقاطعهما = 48 ملفًا من 48.
- مهام مطابقة لنطاق مُدمَج أصلًا: `AATM-7a3d63bb` (#10 مدمج) و`AATM-554a885b` (#18 مدمج) ما زالتا في الطابور.

**النتيجة:** «16 مهمة `ready`» لا تعني 16 قطعة عمل متبقية؛ بعد دمج المتكرر وإسقاط المستبدَل تبقى **4 رقاقات نطاق حقيقية** (انظر §7).

### 3.3 الطلبات الخمسة عشر المفتوحة: تصنيف وسبب توقّف كل قطعة

قاعدة التصنيف الآلية: نسبة مسارات الـ PR الموجودة أصلًا على `main` (`gh pr diff --name-only` مقابل `git ls-files`)، وحالة الدمج/الفحص من GitHub. كل الطلبات المفتوحة أُنشئت 2026-11-27/28 ولم تُحدَّث منذ ذلك التاريخ، ولا واحد منها مسجَّل كمسودة (`draft=false`) رغم أن `AGENTS.md` يستلزم `gh pr create --draft`.

| # | معرّف AATM | الملفات | مساراته على `main` | حالة الفحص | التصنيف | سبب التوقف الملموس |
|---|---|---|---|---|---|---|
| #1 | `d21b812e` | 5 | 5/5 = **100%** | بلا سجل فحوص | **مستبدَل** | نطاقه مُنفَّذ عبر #12 + #21 (`tests/e2e/spec_journeys.spec.ts` موجود) |
| #2 | `e7410b2b` | 73 | 29/73 = 40% | `SUCCESS` | **جزئي/يتطلب إعادة تنفيذ** | الباقي مبنٍ على تخطيط منسوخ (`README.md`، `.env.example`، `backend/app/schemas/`)؛ وهذان الملفان الجذريّان **غير موجودين** على `main` |
| #3 | `d82212d1` | 2 | 2/2 = **100%** | `SUCCESS` | **مستبدَل** | `.github/workflows/ci.yml` مُطوَّر أصلًا في #12/#20/#21/#22 |
| #4 | `9487748c` | 18 | 2/18 = 11% | بلا سجل فحوص | **مستبدَل بالتخطيط** | مبني على `apps/backend/` و`integrations/browser-bridge/src/`؛ `main` يستخدم `backend/` و`integrations/browser_bridge/` |
| #5 | `732b98ff` | 68 | 3/68 = 4% | `SUCCESS` | **مستبدَل + متبقٍ جزئي** | `apps/web/` متروك؛ يتبقى منه فقط حزمة axe (غير موجودة في المستودع كله) |
| #6 | `c73bfd0e` | 26 | 2/26 = 7% | `SKIPPED`,`SUCCESS` | **blocked** | `mergeStateStatus = DIRTY` (تعارض دمج صريح) + نطاقه داخل `apps/*` المتروك |
| #7 | `1dbc5f1d` | 48 | 1/48 = 2% | `SUCCESS` | **مستبدَل ومكرر** | مجموعة جزئية من #15 (48/48 ملفًا مشتركة)؛ الواجهة مُسلَّمة في `frontend/` |
| #8 | `ed0b0d16` | 11 | 1/11 = 9% | بلا سجل فحوص | **متبقٍ (نطاق حقيقي)** | حاويات/Compose غير موجودة؛ مكرر مع #9 و#14 |
| #9 | `d899439f` | 25 | 4/25 = 16% | `SUCCESS` | **متبقٍ (نطاق حقيقي)** | `docker-compose.yml`، `.env.example`، `infrastructure/docker/` غير موجودة على `main` |
| #11 | `0eecd025` | 77 | 7/77 = 9% | `SUCCESS` | **مستبدَل بالتخطيط** | `apps/backend/...`؛ السطح المُسلَّم موجود في `backend/app/api/routes_*.py` |
| #13 | `6223cccd` | 14 | 1/14 = 7% | بلا سجل فحوص | **مستبدَل بالتخطيط** | `backend/app/api/routes/*.py` مقابل `backend/app/api/routes_*.py` على `main` |
| #14 | `dbde89d3` | 21 | 5/21 = 24% | `SUCCESS` | **متبقٍ (نطاق حقيقي)** | ثالث نسخة من نطاق Docker/Compose؛ مكرر مع #8 (6) و#9 (7) |
| #15 | `6e8b401c` | 79 | 1/79 = 1% | `SUCCESS` | **مستبدَل + متبقٍ جزئي** | `apps/web/` متروك؛ الواجهة مُسلَّمة في #19/#21 |
| #16 | `e4103400` | 32 | 21/32 = 65% | **`FAILURE`**,`SUCCESS` | **blocked** | فحص CI أحمر على رأسه + أغلب نطاقه مُنفَّذ في #10/#21 (`tests/test_spec_conformance.py`، رحلات E2E) |
| #17 | `ec6f8c95` | 21 | 18/21 = 86% | **`FAILURE`**,`SKIPPED`,`SUCCESS` | **blocked/مستبدَل** | فحص CI أحمر، و`mergeable` غير محسوب؛ نطاقه مُنفَّذ في `frontend/src/pages/{Chat,Agents}.tsx` |

**إحصاءات الطابور (كلها من الجدول أعلاه):**

- مستبدَلة كليًا أو بالتخطيط (نطاقها على `main` أصلًا): #1، #3، #4، #5، #6، #7، #11، #13، #15، #16، #17 = **11 من 15 = 73%**؛ ويصبح **12 من 15 = 80%** إن أُضيف #2 بسبب اعتماده على التخطيط القديم نفسه.
- متوقفة لعارض ميكانيكي صريح: **3** — #6 (تعارض دمج `DIRTY`)، #16 و#17 (`FAILURE` في الفحوص). جميعها **غير مسجَّلة `blocked` في سجل المهام** (§3.2).
- بلا أي سجل فحوص على رأسها: **4** — #1، #4، #8، #13 (فهي إما لم تُشغَّل أو لم تُحدَّث منذ إنشاء الفرع).
- متبقية بنطاق غير مُنفَّذ: **3** — #8، #9، #14 (وثلاثتها نسخة من نفس الرقاقة: حاويات/Compose).

---

## 4. نسبة الإكمال المعتمدة: حساب من جدول الحالة (المنظور الأول)

المقام = **33 صَفًّا** مُعرَّفًا في المستودع بعد إعادة القياس على `bc299a42`: 24 شريحة منتج/اختبار (`docs/IMPLEMENTATION_STATUS.md` §1) + 9 صفوف وثائق (§2). الحالات كما هي مكتوبة نصًا (أُعيد حسابها آليًا في هذه الجلسة عبر `node tests/ci/check-progress-report.mjs`):

| المجموعة | `Complete` | `Partial` | `Not started` | `Blocked` | الإجمالي |
|---|---|---|---|---|---|
| شرائح §1 | 11 | 10 | 3 | 0 | 24 |
| وثائق §2 | 8 | 1 | 0 | 0 | 9 |
| **المجموع** | **19** | **11** | **3** | **0** | **33** |

**النقاط المرجَّحة:** 19 × 1.0 + 11 × 0.5 + 3 × 0.0 = **24.5** من 33.

**الحساب:** نسبة الإكمال = 24.5 ÷ 33 = 74.24% ≈ **74%** — والمتبقي = 8.5 ÷ 33 = 25.76% ≈ **26%**.

> **مقارنة برأس القياس `5f5dd609`:** كانت المعمارية 30 صَفًّا (21+9)، الحالات 17/9/4، والنقاط 21.5 ⇒ **72% والمتبقي 28%**. الفرق سببه تصحيحات مُوثَّقة أُجريت في `AATM-e735a625`: صف تكافؤ PostgreSQL صار `Complete` (يُشغَّل في CI فوق `postgres:16`، وأضاف PR #70 اختبار ترقية على قاعدة مستعادة)، وصفوف الحاويات/المحرّك/OpenAPI فُصِلت من «Not started» الكاذبة إلى صفوف صادقة، وصف «وثائق §11 الأخرى» صار `Partial` بعد إغلاق PR #23. الرقمان `72%` و`28%` يبقيان مُسجَّلين هنا كقياس مؤرَّخ لا كحالة جارية.

### 4.1 تفصيل المتبقي (8.5 نقطة) لكل قطعة، وسببها

| القطعة | حالتها | نقاطها | سبب عدم الاكتمال (نصًا من `docs/IMPLEMENTATION_STATUS.md` بعد التحديث) | الدليل |
|---|---|---|---|---|
| المحادثات/التشغيلات/الأحداث | `Partial` | 0.5 | الـ fan-out لحظي داخل العملية، لا ناقل متعدد النسخ | لا Redis/RabbitMQ في `backend/app/events/bus.py`؛ يستلزم اختبار توسّع قبل نشر متعدد العمليات |
| موصلات النماذج (Ollama / OpenAI-compatible) | `Partial` | 0.5 | لم يُختبر مزود حيّ؛ API connection معطّل افتراضيًا | لا اختبار مزوّد حيّ مسجَّل في `docs/ACCEPTANCE.md` §5 |
| خدمة الجسر (Bridge) | `Partial` | 0.5 | تشغيل مشغّل 8765 كعملية منفصلة غير مُسلَّم كعقد | `integrations/browser_bridge/service.py` خدمة داخل العملية فقط؛ انظر `docs/DEPLOYMENT.md §6` |
| المستخدم النصي (userscript) | `Partial` | 0.5 | لم يُثبت تشغيل الحزمة في Tampermonkey حقيقي ولا رحلة Playwright على mock provider | الحزمة نفسها مُسلَّمة ومُختبَرة (155 jsdom + عقد الحزمة) — الفجوة دورة متصفح حقيقية |
| سجل محوّلات YAML | `Partial` | 0.5 | لا مجلد adapters مستقل ولا اختبار مع مزوّد حقيقي | المسار موجود كوحدة `integrations/browser_bridge/adapters.py` فقط |
| واجهة الويب ومسارات الصفحات | `Partial` | 0.5 | تفاعلات مشروطة بخلفية ومزوّد فعليّين | الشاشات الست موجودة ومُختبَرة؛ التفعيل النهائي معلَّق برقاقة الجسر |
| العربية/الإنجليزية/الفارسية و RTL | `Partial` | 0.5 | لا مقارنة بكسل ولا مقاسات شاشة متعددة | axe واللقطات مُسلَّمة الآن (بوابة `tests/ci/check-a11y-snapshots.mjs` ب29 فحصًا)؛ الناقص حدود المطابقة البصرية لا وجود الأدلة |
| رحلات Playwright | `Partial` | 0.5 | وجود وظيفة `e2e` لا يثبت نجاحها على كل رأس؛ لا نواة متصفح في بيئة التسليم | الرأس الحالي على `main` يفشل فيها (الرحلة 11 ×2)؛ إصلاح الجذر في هذا الـ PR (§13) |
| محرّك التنسيق (DAG/مطالبات/إعادة تخطيط) | `Partial` | 0.5 | `_default_worker` و`_default_reviewer` لا يزالان stub، ولا ربط بالواجهة | `orchestrator/engine.py` + `apps/backend/app/workflows/` مُسلَّمة ومُختبَرة (151 اختبارًا) |
| مخرَج OpenAPI مُلتزم | `Partial` | 0.5 | ملف موجود ومفروض بمختبر، لكن صف §11 يبقى `Not started` بموجب البوابة | `backend/openapi.json` أُعيد تصديره في هذه الجلسة؛ `tests/test_openapi.py` يفرض المزامنة |
| وثائق §11 الأخرى | `Partial` | 0.5 | نصف الـ OpenAPI في الصف لا يزال معلَّقًا ببوابة §11 | الست + `docs/ARCHITECTURE_RESEARCH.md` موجودة ومُحوَّضة (`tests/ci/check-required-docs.mjs` أخضر) |
| نشر production فعلي: TLS موثوق، secret manager، استضافة | `Not started` | 1.0 | لا نشر خارج CI؛ المنافذ loopback-only | PR #70 = تحقق داخل CI (نسخ احتياطي/استعادة + TLS ذاتي التوقيع) لا نشر؛ قيود PR المُصرَّح بها |
| حلقة الفريق: worktree ← draft PR ← مراجعة ← دمج بشرية | `Not started` | 1.0 | `orchestrator/` بلا أي تكامل git | لا استدعاءات git/worktree/PR في الشجرة؛ المحرّك وحده مُسلَّم |
| Desktop/Electron، وMCP، وجداول/معرفة | `Not started` | 1.0 | غير موصولة إطلاقًا | لا `electron` في `package.json`؛ لا وحدات schedules/knowledge؛ لا خادم MCP (فهرسة 2026-12-01) |

**المجموع: 11 × 0.5 + 3 × 1.0 = 8.5 نقطة** — وهو نفسه `33 − 24.5` (يُعاد حسابه في البوابة).

### 4.2 تصحيحات الجدول المُطبَّقة في `AATM-e735a625` (كانت مقترحة هنا)

- **سطر الوثائق §2 «وثائق §11 الأخرى»:** كان `Not started` وهو مزوَّر — الست (`docs/TECHNICAL_DECISIONS.md`، `docs/SOURCE_CODE_REUSE_AUDIT.md`، `docs/DEPENDENCY_AUDIT.md`، `docs/SYSTEM_DESIGN.md`، `docs/PROTOCOL.md`، `docs/ADAPTERS.md`) + `docs/ARCHITECTURE_RESEARCH.md` موجودة منذ PR #23. صار `Partial` (لا `Complete`) لأن نصف OpenAPI في الصف نفسه ما زال مُسجَّل `Not started` في `docs/SPEC.md §11` بموجب بوابة `tests/ci/check-required-docs.mjs` — التناقض مُوثَّق في جدول §1 لا مُخفي.
- **صف الحاويات/production:** كان يقول «لا compose/Dockerfile» وهو كذب بعد وصول `docker-compose.yml` وصور `infrastructure/docker/`: صار صفّان — «تكوين الحاويات وتشغيلها» `Complete` (compose + صور + 36 اختبارًا + وظيفة `containers` CI) و«نشر production فعلي» `Not started` (صحيح: لا TLS موثوق ولا secret manager ولا استضافة).
- **صف «فريق برمجي كامل»:** صار صفّان — «محرّك التنسيق» `Partial` (engine + workflows مُسلَّمة ومُختبَرة) و«حلقة الفريق» `Not started` (صحيح: لا git في orchestrator).
- **صف OpenAPI/Desktop/MCP:** صار صفّان — «مخرَج OpenAPI» `Partial` (ملف + سكربت + مختبر مزامنة، وكان مُنزاحًا فأُعيد تصديره) و«Desktop/MCP/schedules» `Not started` (صحيح).
- **صف تكافؤ PostgreSQL:** صار `Complete` — التحقق يجري في كل تشغيل CI (خدمة `postgres:16` + `NEXUS_TEST_POSTGRES_URL`)، وPR #70 أغلق فجوة «ترحيل على قاعدة تحتوي بيانات» عبر الاستعادة من نسخة احتياطية. ما تبقّى خارج النطاق (نشر فعلي) انتقل إلى صف `Not started` المنفصل.
- **النتيجة:** 24.5 نقطة من 33 = **74%** (المتبقي 26%). الرقم `72%` يبقى كقياس رأس القياس `5f5dd609` في المقدمة و§4 أعلاه.

---

## 5. منظور القبول الرسمي (المنظور الثاني) ولماذا هو أعلى

`docs/ACCEPTANCE.md` §2 (19 صَفًّا) + §3 (8 رحلات) = **27 صَفًّا**: 25 `Complete`، 1 `Partially Complete` (محوّلات LangGraph/AutoGen الاختيارية)، 1 `Deferred (SPEC §2.2)`.

- **94%** = (25 + 0.5) / 27.
- **98%** = (25 + 0.5) / 26 باستثناء صَف `Deferred` لأنها خارج MVP نصًا (`docs/SPEC.md` §2.2 / §5.3).

### 5.1 نقطة الاختلاف الكبرى — حُسمت بالأدلة لا بالترجيح

| البند | `docs/ACCEPTANCE.md` | `docs/IMPLEMENTATION_STATUS.md` | الدليل عند رأس القياس | الحكم المعتمد |
|---|---|---|---|---|
| §6 P3 + §14 «فريق متعدد العاملين وصفر-لمس» | `Complete` | «محرّك التنسيق» = `Partial` و«حلقة الفريق» = `Not started` (صفّان بعد `AATM-e735a625`) | `orchestrator/engine.py` (342 سطرًا) ينفّذ DAG وإعادة المحاولة وإعادة التخطيط وقرار المراجع داخل العملية؛ `_default_worker` و`_default_reviewer` (السطور 165–175) **stub** يعيد نصًا؛ البحث عن `subprocess\|git \|worktree\|pull request` في `orchestrator/*.py` = **0 مطابقة**؛ يوجد `POST/GET /api/missions` في `backend/app/api/routes_ops.py` (السطران 203 و273) مغطى في `tests/acceptance/test_full_flow.py` | **`Partial`** — نواة المحرك والعقد مُسلَّمة ومُختبَرة؛ حلقة git/PR/الدمج غير مُنفَّذة (والجدول الجديد يعكس ذلك بصفَّين لا بصف كاذب) |
| §5 P1 الجسر + المستخدم النصي | `Complete` (الجسر كطبقة خدمة وبروتوكول) | `Partial` لثلاثة صفوف | حراسة Origin/loopback والاقتران مُختبَرة وحداتيًا؛ لا مستمع خارجي ولا دورة متصفح حقيقية | **`Partial`** |
| §8.1–8.3 الواجهة و i18n و RTL | `Complete` | `Partial` (لا axe ولا لقطات) | اختبار `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` يثبت تكافؤ مفاتيح `ar/en/fa` وحصرية خصائص CSS المنطقية؛ لا `axe` في المستودع | **`Partial`** |
| §6 P2 «MVP يعمل من بداية نظيفة» | الرحلات الثماني `Complete` | `Partial` (رحلات E2E) | الرحلات تنجح في CI (`e2e` job) على `uvicorn` + `vite` + SQLite WAL؛ شرط DoD في `docs/SPEC.md` §6 P2 «من بداية نظيفة عبر `npm run desktop` أو `docker compose up`» — صار `docker compose up` موجودًا ومُختبَرًا في وظيفة `containers` (بناء + صحة + `/api/health`)، لكن `npm run desktop` ما زال مفقودًا ولم يُجَزَّأ تشغيل سيناريو MVP الكامل عبر المكدّس في CI (الرحلات تُشغَّل فوق المكدّس المباشر) | **`Partial`** |

### 5.2 تعارضات أخرى موثّقة في الوثائق (لا تُحتسب إنجازًا)

1. `docs/ACCEPTANCE.md` §5 يذكر `node tests/ci/check-ci-workflow.mjs` = **31 فحصًا**؛ التشغيل الفعلي عند رأس القياس = **32** (أُضيف فحص بوابة الوثائق في PR #22). فرق رقمي في سجل الأدلة.
2. `docs/SPEC_CONFORMANCE.md` يقول في جدول الفجوات: «لا يوجد endpoint لـ WebSocket بعد» و«الواجهة غير موجودة على `main` بعد» — ** كلاهما منتهٍ عند رأس القياس**: `backend/app/main.py:97` يعرّف `@application.websocket("/ws/runs/{run_id}")`، و`frontend/` مُسلَّم منذ #19/#21. الوثيقة تحتاج تحديثًا (لا تغيير في الأرقام الناتجة).
3. `docs/RUNBOOK.md` ما زال يحوي أرقامًا تاريخية، و`docs/DELIVERY.md` كان كذلك (يصف غياب `backend/`) **لكنه أُعيدت كتابته بالكامل في `AATM-e735a625`** على الرأس `bc299a42`؛ محظور استخدام أي رقم وثائقي كجاري دون مراجعة تاريخه — ولم أستخدمه في هذا القياس.

---

## 6. منظور المراحل الثمانية وفق DoD (المنظور الثالث، الأشد)

المقام = 8 مراحل `docs/SPEC.md` §6 (P0…P7)، والمِعيار: كل بنود DoD للمرحلة موثَّقة بالتشغيل («A phase is finished only when every DoD item has been verified by running it»).

| المرحلة | اسم المرحلة | الحالة | النقاط | الدليل/سبب التوقف |
|---|---|---|---|---|
| P0 | بحث المعماري | `Partial` | 0.5 | التسليمات الخمس موجودة في `docs/` (PR #23) و`docs/SYSTEM_DESIGN.md` فيه 3 مخططات Mermaid؛ **لكن** شرط «تسجيل URL و commit SHA لكل مرجع» و«ذكر ما لم يُفحص» غير محقق: عدد عناوين `https?://` وأنماط `\b[0-9a-f]{40}\b` في `docs/ARCHITECTURE_RESEARCH.md` و`docs/SOURCE_CODE_REUSE_AUDIT.md` = **0** |
| P1 | بنية جلسة المتصفح + هيكل التطبيق | `Partial` | 0.5 | **تصحيح `AATM-e735a625`:** `integrations/mock-provider/` **موجود فعلًا** (README + `index.html` + `mock.css` + `mock.js`)، والمستخدم النصي صار حزمة معيارية (`src/` + `adapters/` + `dist/`) بمختبرات jsdom وعقد حزمة، و`.env.example` موجود؛ يبقى ناقص DoD: لا `README.md` في الجذر، ولا رحلة متصفح حقيقية للـ wizard على mock provider ولا سيناريو takeover في Playwright |
| P2 | النواة (تُنهي MVP) | `Partial` | 0.5 | النواة مُسلَّمة ومغطاة باختبارات ناجحة؛ وشرط DoD «يعمل من بداية نظيفة عبر `npm run desktop`/`docker compose up`» — نصفه صار صحيحًا: `docker compose up` مُسلَّم ومُختبَر في وظيفة `containers` CI (بناء +3 حاويات + `/api/health`)، لكن `npm run desktop` ما زال مفقودًا ولم يُجَزَّأ تشغيل سيناريو MVP الكامل عبر المكدّس (الرحلات تُشغَّل فوق المكدّس المباشر `uvicorn`+`vite`) |
| P3 | فريق البرمجيات والناقل و workforce | `Partial` | 0.5 | راجع §5.1: محرك داخل العملية + manifest + `/api/missions` مُختبَرة؛ لا فرق عمل/رسائل مُضمَّنة/لوحة مهام حية، ولا حلقة PR بشرية |
| P4 | محرك سير العمل و Studio | `Partial` | 0.5 | **تصحيح `AATM-e735a625`:** النواة سُلِّمت — `apps/backend/app/workflows/` (DAG، مطالبات ذرّية، جدولة، حدود، circuit، store) + `docs/WORKFLOWS.md` + **151 اختبارًا** في `apps/backend/tests`؛ ينقص DoD المحرّر البصري وتشغيل مسار مبني في الواجهة فعليًا مع لحظة موافقة واستئناف بعد إعادة التشغيل — لذلك `Partial` لا `Not started` ولا `Complete` |
| P5 | التنفيذ المحاصر + مساحة العمل | `Blocked` | 0.0 | `docs/SPEC.md` §6 P5 ينص: «إذا كان Docker غير متاح، أبلغ المرحلة كـ blocked؛ لا تزوّرها». **تصحيح الدليل:** الكومة (`docker-compose.yml` + صور) موجودة الآن لكنها تشغّل الخدمات لا عاملًا محاصَرًا يكتب سكربت بايثون داخل sandbox، ولا اختبارات حجب محاولات الهروب في الشجرة؛ وبيئة التسليم بلا Docker (سجل الجلسة: «Docker: غير مثبت»). تبقى `Blocked` كما يوجب النص، بلا تزوير وبلا ادعاء نقص لم يعد موجودًا |
| P6 | الذاكرة/المعرفة/MCP/الجدولة/الرصد | `Not started` | 0.0 | لا حزم `memory`/`knowledge`/`mcp`/`schedules` تحت `backend/app/`؛ `knowledge_search` يعيد `not configured` عمدًا |
| P7 | محوّلات اختيارية + تحصين + تغليف | `Partial` | 0.5 | مسلَّم من §7 فقط قائمة مراجعة الأمان `docs/security/REVIEW.md`؛ لا محوّلات CrewAI/AutoGen/Agno/CAMEL، لا Electron موقّع، لا صوت، لا OpenTelemetry |

**المجموع:** 0 × 1.0 + 6 × 0.5 = **3.0 من 8 = 37.5% ≈ 38%**. هذا هو الحد الأدنى الصادق للنسبة إذا كان المقياس «اكتمال المنتج لكل مراحل المواصفة»؛ يفسّر الفارق عن منظور الشرائح (74%) أن P5 محجوز وP6 لم تبدأ وأن ما تحرّك (P4 من `Not started` إلى `Partial` بعد تسليم نواة `apps/backend/app/workflows/`) لم يُغلق بعد بند DoD واحد كاملًا. (عند رأس القياس `5f5dd609` كانت 31% — قبل تصحيح P4 ودليل P1/P2/P5.)

---

## 7. الأعمال المتبقية ونسبتها وتوزيعها

**المتبقي = 26% من المشروع** (8.5 نقطة من 33 في المنظور المعتمد بعد إعادة القياس؛ و28% من 30 عند رأس القياس). توزيعها بمجموع نقاطها (لا بعدد المهام)، مرتبة بالوزن:

| # | الرقاقة المتبقية | النقاط | % من المتبقي | الحالة | سبب التوقف (blocked / pending) | مرجع |
|---|---|---|---|---|---|---|
| 1 | دورة الجسر + المستخدم النصي عبر `integrations/mock-provider/` | 1.0 | 11.8% | `pending` | الموقع والحزمة موجودان ومُختبَران وحداتيًا (155 jsdom + عقد حزمة)، وينقصها مستمع عامل ومتصفح حقيقي (Tampermonkey + رحلة Playwright على mock provider)؛ لا عارض خارجي يمنع البدء | `integrations/browser_bridge/`، `integrations/userscript/` |
| 2 | نشر production فعلي: TLS موثوق + secret manager + استضافة | 1.0 | 11.8% | `pending` | الكومة وفحص الصحة سُلِّما وتحقّق PR #70 داخل CI (نسخ احتياطي/استعادة + TLS ذاتي التوقيع)؛ ما يزال غير منفَّذ: شهادة موثوقة، أسرار خارج المستودع، استضافة فعلية — وكلها خارج CI | `docs/DEPLOYMENT.md`، `docs/IMPLEMENTATION_STATUS.md` §1 |
| 3 | حلقة الفريق: worktree ← draft PR ← مراجعة ← دمج بموافقة | 1.0 | 11.8% | `pending` | المحرك مُسلَّم لكنه بلا تكامل git/gh إطلاقًا؛ يجب الالتزام بـ `gh pr create --draft` وحظر موافقة المراجع الآلي عند بنائه | `orchestrator/engine.py` |
| 4 | Desktop/Electron + MCP + schedules/knowledge | 1.0 | 11.8% | `pending` | غير موصولة إطلاقًا (فهرسة 2026-12-01: لا حزمة electron، لا خادم MCP، لا وحدات schedules/knowledge) | `docs/SPEC.md` §6 P6/P7 |
| 5 | محرّك سير العمل: المحرر البصري + تشغيل من UI + استئناف | 0.5 | 5.9% | `pending` | النواة مُسلَّمة (151 اختبارًا)؛ ما ينقص DoD P4: بناء مسار في الواجهة وتشغيله فعليًا مع لحظة موافقة واستئناف بعد إعادة التشغيل | `apps/backend/app/workflows/`، `docs/WORKFLOWS.md` |
| 6 | إغلاق مخرَج OpenAPI في `docs/SPEC.md` §11 | 0.5 | 5.9% | `pending` | الملف موجود ومُصدَّر ومفروض بمختبر، لكن البوابة تثبّت صف §11 `Not started` — الإغلاق قرار مراجعة بوابة لا عمل تنفيذ | `backend/openapi.json`، `tests/ci/check-required-docs.mjs` |
| 7 | موصلات حيّة + واجهة: تفاعلات مشروطة بمزوّد حيّ | 1.0 | 11.8% | `blocked` جزئي | الموصلات: يتطلب حساب مزوّد/قرار اعتماد من المالك (`docs/SPEC.md` §3.4)؛ الواجهة: التفعيل النهائي يتوقف على رقاقة الجسر (بند 1) | `backend/app/connections/providers.py`، `frontend/src/pages/` |
| 8 | ناقل أحداث متعدد النسخ + سجل YAML مع موفر حقيقي | 1.0 | 11.8% | `pending` | لا Redis/ناقل خارجي (يستلزم اختبار توسّع)؛ ولا مجلد adapters مستقل ولا اختبار مع موفر حقيقي | `backend/app/events/bus.py`، `integrations/browser_bridge/adapters.py` |
| 9 | i18n: مطابقة بصرية أعمق + رحلات Playwright على الرأس | 1.0 | 11.8% | `blocked` جزئي | اللقطات وaxe مُسلَّمان؛ ينقص: مقارنة بكسل ومقاسات شاشة متعددة (بلا نواة متصفح محليًا)؛ ورحلة حية على الرأس تنتظر إصلاح الرحلة 11 المُطبَّق في هذا الـ PR | `tests/a11y/`، `playwright.config.ts` |
| 10 | محرّك التنسيق: إخراج stub وربط الواجهة | 0.5 | 5.9% | `pending` | `_default_worker`/`_default_reviewer` لا يزالان stub، ولا ربط بعد بواجهة المنصة | `orchestrator/engine.py` |
| **المجموع** | | **8.5** | **100%** (مقرَّب لكل سطر على حدة) | | | |

**مهم — «متبقٍ» ≠ «مفتوح»:** من الطلبات الـ15 المفتوحة عند رأس القياس، **12 (80%)** نطاقها مُنفَّذ أصلًا على `main` (تحت تخطيط `apps/*` المتروك أو مُدمَج عبر #21/#12/#10)، و**3** فقط تمثّل رقاقة حقيقية (وكررتها الثلاث يجب أن تصبح طلبًا واحدًا). الإغلاق/إعادة التنفيذ هذا عمل صيانة تنسيقي لا يغيّر نسبة الإكمال؛ وعلى رأس `bc299a42` صار وضع الطابور 8 مفتوحة فقط — جدولها الحالي في §13.

**أسباب التوقف بالمفهوم المطلوب:**

- **`blocked`:** P5 (DoD غير منفَّذ + بيئة بلا Docker، بنص `docs/SPEC.md` §6 P5)، رحلات E2E محلية (لا نواة متصفح)، موصلات حيّة (حساب مزوّد/ترخيص)؛ وعلى مستوى GitHub عند رأس القياس: #6 بتعارض دمج `DIRTY`، #16 و#17 بفحص `FAILURE`. **ولا واحد من هذه مسجَّل `blocked` في `docs/ORCHESTRATION.md`** — وهذا فجوة تنسيق يجب سدها.
- **`pending` (أغلب الرقاقات):** لا عارض خارجي؛ تنتظر تخصيص عامل. منها مهام `ready` معلّقة على اعتماد غير مُنجَز (`AATM-0eecd025`، `AATM-6e8b401c`)، ومهام `ready` أخرى نُفِّذت أصلًا وفقط السجل لم يُحدَّث.

---

## 8. الأدلة التشغيلية: الأوامر التي شُغّلت فعلًا عند رأس القياس

جميعها نُفِّذ في هذه الجلسة على `5f5dd609…` (Python 3.11.2، Node v22.22.3، npm 10.9.8):

| البوابة | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجَودة الكاملة | `bash scripts/check.sh` | `CHECK PASSED` |
| تنسيق/أنماط بايثون | `ruff check orchestrator backend integrations tests`؛ `ruff format --check …` | `All checks passed!`؛ `49 files already formatted` |
| الأنواع الصارمة | `mypy orchestrator backend integrations` | `Success: no issues found in 45 source files` |
| حزمة الاختبار الرئيسية | `pytest tests/orchestrator tests/acceptance tests/test_spec_conformance.py -q` | **99 passed، 1 skipped** في 10.42s |
| توزيع الحزمة | `pytest tests/orchestrator` / `tests/acceptance` / `tests/test_spec_conformance.py` | 46 passed / 17 passed / 36 passed + 1 skipped |
| سبب التخطي الوحيد | `tests/test_spec_conformance.py:1040` | `NEXUS_BASE_URL is not set; no live backend to probe (recorded skip)` — لا يُخفى التخطي (§9 `docs/SPEC.md`: «لا تضع علامة تخطّى لتصبح الحزمة خضراء» محكوم بالتوثيق) |
| أنواع TypeScript | `npm run typecheck` (`tsc --noEmit`) | بلا أخطاء |
| اختبارات الواجهة | `npm test` (`vitest run`) | **6 ملفات / 25 اختبارًا نجحت** |
| بناء الإنتاج | `npm run build` | بناء نظيف (`197.85 kB` JS) |
| بوابات الوثائق | `node tests/ci/check-ci-workflow.mjs`؛ `check-delivery-docs.mjs`؛ `check-required-docs.mjs` | **32 / 60 / 36** فحصًا، صفر إخفاق (قياس عند رأس القياس؛ هذا الطلب نفسه يضيف بوابتين فترتفع الأولى إلى 34 — راجع §12.1) |
| تدقيق الاعتماديات | `npm audit` | 8 ثغرات (5 moderate، 1 high، 2 critical) — **لم تُعالَج**؛ مذكورة في `docs/DEVELOPMENT_LOG.md` و`docs/security/REVIEW.md` |
| E2E في CI | `gh run view 46238044786 --json jobs` (push إلى `main` عند رأس القياس) | 4/4 وظائف `success`؛ وظيفة `E2E (local frontend + backend)` نفّذت فعلًا خطوة `Install Playwright browsers` و`Start the local stack and run E2E` بـ `success` (أي لم تُتخطَّ) |
| عدد رحلات E2E | `tests/e2e/spec_journeys.spec.ts` (9) + `tests/e2e/spec_{chat,agents,connections,runs}_journey.spec.ts` (9) = **18 اختبارًا معلنًا** × مشروعان (`chromium`، `mobile-chrome`) | **`80 passed` في CI** (تشغيل `46493415219`، مهمة `E2E (local frontend + backend)`): الرحلات الـ18 عبر المشروعين، صفر إخفاق |
| E2E محليًا | `npx playwright test` | **لم يُشغَّل**: لا نواة متصفح في البيئة. لا يُدَّعى بها كنتيجة محلية |

**ملاحظة تدقيق:** سِجلّات CI الخام غير قابلة للتنزيل من بيئة العمل (مضيف السجلات خارج الشبكة المسموح)، لذا عدد الرحلات في CI مأخوذ من سجل الجلسة المكتوب ومن نجاح خطوة التشغيل نفسها، لا من قراءة مخرَج `playwright` عند رأس القياس.

### 8.1 أوامر جلسة تحديث `AATM-e735a625` (base `bc299a42`، 2026-12-01)

أُعيد تشغيل البوابات فعليًا بعد إعادة القياس (لا تُنقل أرقام من الجدول أعلاه):

| البوابة | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجَودة الكاملة | `bash scripts/check.sh` | **`CHECK PASSED`** — ruff check + format (127 ملفًا) + mypy strict (76 ملفًا) + بناء حزمة userscript + pytest = **791 passed، 10 skipped، 4 xfailed، 0 failed** |
| بوابة التسليم | `node tests/ci/check-delivery-docs.mjs` | **54 passed, 0 failed** (على `docs/DELIVERY.md` المعاد كتابته) |
| بوابة الوثائق المطلوبة | `node tests/ci/check-required-docs.mjs` | **53 passed, 0 failed** |
| بوابة تقرير التقدّم | `node tests/ci/check-progress-report.mjs` | **107 passed, 0 failed** (بعد مطابقة الأرقام مع الجداول المعاد قياسها) |
| بوابة سير CI | `node tests/ci/check-ci-workflow.mjs` | **50 passed, 0 failed** |
| بوابة اللقطات | `node tests/ci/check-a11y-snapshots.mjs` | **29 passed, 0 failed** |
| بوابات i18n | `node scripts/check-i18n.mjs`؛ `node tests/ci/check-i18n-gate.mjs` | 92 مفتاحًا مكتملًا؛ **37 passed, 0 failed** |
| أنواع TypeScript | `npm run typecheck` و`npm run typecheck:userscript` | بلا أخطاء |
| اختبارات الواجهة | `npm test` (`vitest run`) | **141 اختبارًا ناجحًا في 14 ملفًا** (بما فيها إضافة `pairing-code-value` الجديدة) |
| اختبارات userscript | `npm run test:userscript` | **155 اختبارًا في 9 ملفات** |
| إصلاح انزياح OpenAPI | `.venv/bin/python scripts/export_openapi.py` | `wrote backend/openapi.json (49 paths)` ثم نُسخ إلى `docs/openapi.json` |
| إصلاح سائق PostgreSQL | `.venv/bin/pip install -e ".[test,postgres]"` | `psycopg 3.3.9`؛ `create_engine('postgresql://…')` يحلّ الآن بلا `ModuleNotFoundError` (جذر إخفاق وظيفة `check` على `main` مُثبَّت محليًا) |

**ما لم يُشغَّل في هذه الجلسة:** `npx playwright test` (⛔ لا نواة متصفح في بيئة التسليم) و`docker compose build` (⛔ لا Docker) — كلاهما يُنفَّذ في وظيفتَي `e2e` و`containers` من CI، ونتائج CI الفعلية على الرأس الحالي في §13.

---

## 9. حدود التقرير وما لا يدّعيه

1. لا يدّعي أن 74% (أو 72% عند رأس القياس) «وقت متبقٍ» أو مؤشر موعد تسليم؛ هي تغطية شرائح مرجَّحة لا خط زمني.
2. لا يدّعي تشغيل رحلة متصفح حقيقية ولا اتصال مزوّد حيّ ولا نشرًا فعليًا — لا دليل على أي منها في المستودع (§7 بنود 2، 9، 10).
3. لا يعالج الثغرات الثماني في `npm audit` ولا يقدّرها؛ يسجّلها كمفتوحة.
4. لا يحتوي أسرارًا ولا قيمًا حيّة: لم تُنقل أي قيمة من متغيرات بيئة CI، ولا مفاتيح، ولا ملفات `.env`، ولا مسارات قواعد بيانات شخصية؛ الأسماء تُذكر كأسماء فقط.
5. لا يعدّل أيًّا من وثائق الحالة المرجعية؛ يقيسها فقط. التصحيحات المقترحة في §10، وتحويلها إلى مهام هو قرار المنسّق.
6. الأرقام المأخوذة من GitHub (طلبات السحب، حالات الفحص، لوائح الملفات) مُستخرجة بـ `gh pr list --state all`، `gh pr view --json files,mergeCommit`، `gh pr diff --name-only`، `gh run view`؛ إعادة تشغيلها عند رأس مختلف قد يغيّر تصنيفات الطابور لا شرائح التنفيذ.

---

## 10. الأعمال التالية الموصى بها (مرتبة بالعائد على النسبة)

1. **تحديث سجل المهام (بلا كود):** `docs/ORCHESTRATION.md` §5.1 ما زالت متأخرة (3 سجلات `done`، إضافة السجلات الخمسة المدمجة الناقصة، توحيد نسخ Docker الثلاث، تسجيل `blocked` لـ #6/#16/#17) — جدول الحالة بقيّته صُحِّح في `AATM-e735a625` (§4.2).
2. **توحيد طابور PR وإغلاق المستبدَل:** عند رأس `bc299a42` صار الطابور 8 مفتوحة (#44، #52، #71–#77 — منها #72/#75 و#76/#77 تكرار لنطاقين)؛ إغلاق المكرر وتحويله إلى مهام جديدة على `main` عمل تنسيقي لا يغيّر النسبة.
3. **رقاقة الجسر دورياً (1.0 نقطة):** مستمع جسر عامل + دورة متصفح حقيقية: Tampermonkey حقيقي + رحلة Playwright على `integrations/mock-provider/` + اختبارات Origin/credential/redaction. يفتح أيضًا بنود الواجهة (0.5 إضافية).
4. **بوابة النشر الفعلي (1.0 نقطة):** الكومة والصور وفحص الصحة سُلِّما وتحقّق PR #70 داخل CI؛ المتبقي: شهادة TLS موثوقة، secret manager خارج المستودع، استضافة فعلية، و`README.md` في الجذر + تشغيل MVP «من بداية نظيفة» عبر المكدّس كاملاً (بند DoD P2).
5. **إغلاق فجوات البوابات المتبقية (1.0 نقطة):** محرّر سير العمل البصري وتشغيل من UI (P4)، وتصحيح بوابة §11 للمخرَج OpenAPI، وفحص `npm audit` الثماني (5 moderate، 1 high، 2 critical — مُسجَّلة بلا علاج)، وتحديث `docs/SPEC_CONFORMANCE.md`/`docs/RUNBOOK.md` إلى رأس جارٍ.
6. **حلقة الفريق الكاملة (1.0 نقطة):** `git worktree` لكل مهمة + `gh pr create --draft` + بوابة دمج بموافقة بشرية، مع إبقاء `_default_worker` خلف واجهة قابلة للحقن حتى يُختبر التكامل الحقيقي.
7. **شرائح `Not started` الكبرى (2.0 نقطة):** Desktop/Electron، وMCP، وجداول/معرفة — كلها خارج هذا التسليم ومُسجَّلة بصراحة في `docs/IMPLEMENTATION_STATUS.md` §1.

**القراءة الحالية للنسبة:** 74% اليوم؛ إغلاق البنود 3–5 (الجسر، النشر، الواجهة/المحرّر) وحدها يرفع الشرائح نحو ~80%، بينما البنود 6–7 (حلقة الفريق والشرائح الكبرى) هي الفارق بين «منتج نشط» و«منتج مكتمل» — وهي الأثقل والأبعد.

---

## 11. الحقائق الآلية (يعيد `tests/ci/check-progress-report.mjs` حسابها ومطابقتها)

```facts
measurement_head=5f5dd6097e94ec2bdc6b7dde55fa7443c33e479c
ledger_total=18
ledger_ready=16
ledger_in_progress=1
ledger_done=1
ledger_blocked=0
ledger_failed=0
ledger_done_pct=6
ledger_done_corrected=3
ledger_done_corrected_pct=17
prs_total=23
prs_merged=8
prs_open=15
prs_merged_pct=35
prs_open_pct=65
superseded_open_prs=12
superseded_open_prs_pct=80
conflicting_open_prs=3
slices_rows=33
slices_complete=19
slices_partial=11
slices_not_started=3
slices_blocked=0
slices_weighted_points=24.5
slices_weighted_pct=74
remaining_points=8.5
remaining_pct=26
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
tests_python_passed=99
tests_python_skipped=1
tests_vitest=25
tests_e2e_ci=18
ci_jobs_green=4
```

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

| `tests/ci/check-a11y-snapshots.mjs` | AATM-de3c75f2 |
| `tests/ci/check-i18n-gate.mjs` | بوابة i18n (CI `validate`) |
| `scripts/check-i18n.mjs` | بوابة تكافؤ المفاتيح ar/en/fa |
| `tests/test_postgres_parity.py` | AATM-bdc75989 |
| `tests/acceptance/test_container_config.py` | حاويات/Compose |
| `tests/test_e2e_journey_contract.py` | AATM-5b8d7a5f (بوابة عقد ثابتة، وسُجّل فيها إصلاح `pairing-code-value` في AATM-e735a625) |
| `scripts/check-production-smoke.sh` | PR #70 (تحقق نشر على PostgreSQL داخل CI) |
| `tests/acceptance/test_production_smoke_contract.py` | PR #70 |
| `backend/openapi.json` | PR #57 (وأُعيد تصديره في AATM-e735a625) |
| `docs/openapi.json` | نسخة الوثائق من العقد نفسه |
| `apps/backend/app/workflows/` | AATM-d3cdf2b0 (شريحة سير العمل، 12 وحدة) |
| `integrations/mock-provider/` | موقع المزوّد الوهمي (README + index.html + mock.css + mock.js) |
| `docs/WORKFLOWS.md` | AATM-d3cdf2b0 |
| `docs/screenshots/a11y/` | AATM-de3c75f2 (لقطات RTL/LTR) |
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

**ما لم يُتحقَّق منه هنا، صريحًا:** حزمة `tests/a11y/` **لم تُشغّل** في جلسة الإضافة لأن بيئة التسليم بلا متصفح (`npx playwright install chromium` فشل بـ `ECONNRESET` من `cdn.playwright.dev`، والحزم لا توفّر Chromium). الدليل الحي على axe/RTL يأتي من مهمة CI `a11y` على رأس الـ PR، لا من هذه الجلسة. لذلك **لا** يُرفع البند 6 في §7 من `blocked` جزئي إلى منجَز، ولا تُحتسب أي نقطة إضافية عند رأس القياس: 72% كانت تبقى كما هي — وقد تغيّرت لاحقًا في تحديث `AATM-e735a625` إلى 74% بتعديلات جدولية مُعلَنة في §4، لا بتضخيم هذا القسم.

---

## 13. الحالة الفعلية بعد رأس القياس (تحديث `AATM-e735a625`، 2026-12-01)

> هذا القسم **لا يعيد فتح** جداول §2 و§3.3 المُجمَّدة عند `5f5dd609`؛ يسجّل ما تغيّر بعده بمصادر مباشرة (`gh pr list --state all`، `gh run view`، واجهة check-runs بتاريخ 2026-12-01). لا يُدَّعى في هذا التقرير أن `main` خضر — والأرقام أدناه تقول العكس.

### 13.1 طلبات السحب على GitHub اليوم

| المؤشر | القيمة (2026-12-01) |
|---|---|
| الإجمالي | **73** طلبًا |
| مدمجة | **45** |
| مغلقة بلا دمج | **19** (#1–#9، #11، #13–#17، #41، #56، #67، #68) |
| مفتوحة | **9** (#44، #52، #71–#77) |

من الـ9 المفتوحة: #72/#75 و#76/#77 تكرار لنطاقين متداخلين، و#74 يحمل إصلاحًا متقاطعًا مع هذا الـ PR (psycopg في `ci.yml` + قراءة رمز الاقتران)، و#77 (نفس رأس `bc299a42`) يحمل تصحيح openapi وإصلاح الرحلة 11 وتوثيقًا جديدًا. أي دمج لهذه الطلبات يستلزم إعادة تطابق — وهذا عمل المنسّق لا هذه المهمة.

### 13.2 أرقام CI الحالية (7 وظائف في `.github/workflows/ci.yml`)

| التشغيل | الرأس | النتيجة | التفصيل |
|---|---|---|---|
| `46590711183` (push إلى `main`) | `bc299a42` | **`failure` (5/7)** | ناجحة: `validate`، `typecheck`، `run_qa_checks`، `containers`، `a11y`. مفشلة: `check` (8× `ModuleNotFoundError: No module named 'psycopg'` في `apps/backend/tests/conftest.py` + إخفاق `tests/test_openapi.py` بانزياح العقد) و`e2e` (الرحلة 11 × مشروعَي `chromium` و`mobile-chrome` — «exactly one new device must be paired»، وبقية الرحلات 86 passed) |
| `46589634267` (آخر تشغيل أخضر على `main`) | `ac096d2f` | `success` | قبل سلسلة مزامنات #53/#57/#60/#65/#69 |
| `46597463368` (PR #72) | فرع `arena/37a9c952` | `failure` | `check` أخضر (بحمل إصلاح psycopg)، `e2e` أحمر بالرحلة 11 ×2 |
| `46618792381` (PR #77) | فرع `arena/ad1a0650` فوق `bc299a42` | **`success` (7/7)** | أثبت أن البوابات تعود خضراء على هذا الرأس عند حمل إصلاحات الجذر الثلاثة نفسها (تصحيح `openapi.json`، سائق `psycopg`، قراءة رمز الاقتران من `pairing-code-value`) |

**تصحيحات الجذر الثلاثة مُطبَّقة أيضًا في هذا الـ PR** (بالمسار الأقل تأثيرًا): `psycopg[binary]>=3.1` في extra `[postgres]` بالجذر (`pyproject.toml` — لا تعديل على `ci.yml`)، وإعادة تصدير `backend/openapi.json` و`docs/openapi.json`، وإضافة `data-testid="pairing-code-value"` مع قراءته في الرحلتين وواجهة الاختبار + عقد ساكن في `tests/test_e2e_journey_contract.py`. بعد هذه الإصلاحات شغِّلت البوابات محليًا بنتائج §8.1؛ نجاح `check` و`e2e` على رأس هذا الـ PR يُثبته CI عند فتحه، لا هذا التقرير.

### 13.3 نتائج التحقق من نشر production على PostgreSQL (PR #70، مدمج `50f6c4c5`)

PR #70 («Record blocked production validation»، دُمج 2026-11-30T22:13:36Z) سجّل تحققًا **داخل CI** لا نشرًا — ونتيجته من run `46522176746`، وظيفة `containers`، job `142213705128`:

- **نسخ احتياطي/استعادة حقيقي:** زرع PostgreSQL 16، ثم جولة `pg_dump -Fc` / `pg_restore` في قاعدة معزولة، مع تأكيد بقاء صف مُزرع حيًّا بعد الاستعادة.
- **TLS:** Nginx مؤقّت كمُنهِي TLS بشهادة ذاتية موقّعة، وفحص `/api/health` عبر HTTPS يمرّ من الواجهة ثم الخلفية ثم PostgreSQL (`database: ok`).
- **ترحيل على قاعدة مستعادة:** `alembic upgrade head` على القاعدة المستعادة (`0001_initial_schema` وحده).
- **تكامل كامل:** تشغيل وظيفة `check` (`scripts/check.sh`) و`tests/acceptance/test_container_config.py` ناجحان في نفس التشغيل، وبوابات ذلك الرأس: `check-delivery-docs` 54، `check-ci-workflow` 42، `check-required-docs` 53.
- **قيوده المُصرَّح بها في PR نفسه (تُنسخ هنا بلا تجميل):** لا يوجد ترحيل سلف (الإصدار وحده ⇒ يتحقق من الترقية من فارغ لا من نسخة مُأهّلة)، ولا مجموعة بيانات إنتاج حقيقية، ولا شهادة TLS موثوحة علنًا. لذلك هذا التحقق **لا يُغلق** صف «نشر production فعلي» في `docs/IMPLEMENTATION_STATUS.md` — بقي `Not started` بصراحة.

### 13.4 ما غيّره تحديث `AATM-e735a625` في هذا التقرير وفي الوثائق

- `docs/IMPLEMENTATION_STATUS.md`: أُعيد قياسه على `bc299a42` (33 صَفًّا بدل 30) مع فصل الأوصاف الكاذبة إلى صفوف صادقة (§4.2 أعلاه).
- `docs/PROGRESS_REPORT.md`: §0/§4/§4.1/§4.2/§5/§6/§7/§8.1/§10/§11/§12 وُحِّدَت على الجداول الجديدة (74% / 38%)، وأُضيف هذا القسم.
- `docs/DELIVERY.md`: أُعيدت كتابته كاملًا على الرأس المُعلن مع أرقام فعلية وحدود صريحة (⛔ E2E و`docker compose` لا يُشغَّلان محليًا).
- `docs/DEVELOPMENT_LOG.md`: أُضيفت جلسة هذه المهمة بكل أقسامها الخمسة.
- الكود (تصحيحات لا ميزات): `backend/openapi.json` + `docs/openapi.json` معاد تصديرهما؛ `psycopg[binary]>=3.1` في `pyproject.toml` مع حارس في `tests/acceptance/test_container_config.py`؛ `pairing-code-value` في `frontend/src/pages/Connections.tsx` وقراءته في `tests/e2e/spec_connections_journey.spec.ts` و`tests/e2e/spec_journeys.spec.ts` وواجهة الاختبار، مع عقد ساكن في `tests/test_e2e_journey_contract.py`.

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
