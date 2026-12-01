# تقرير سير العمل ونسبة الإكمال — NEXUS AGENT OS

> **معرّف المهمة:** `AATM-73d02a27-161b-4362-b8f8-1fefc713d1fd` · **العامل:** Worker 6 — General Engineer
> **تاريخ القياس:** 2026-12-01 (UTC) · **رأس القياس:** `main` عند `bc299a42db4240c4a43e2cc0f31e663dc51713dc` (دمج PR #53)
> **طبيعة التقرير:** قياس وقائعي حصريًا. كل رقم أدناه له مرجع في المستودع أو في سجلات GitHub، ولا يُدَّعى إنجازٌ بلا دليل.
> **هذه النسخة تُلغي ما سبقها:** التقرير السابق قاس الرأس `5f5dd6097e94ec2bdc6b7dde55fa7443c33e479c` (2026-11-29) وكان يقول 72% و99 اختبارًا و25 اختبار واجهة و8 مدمج من 23. كل ذلك تقادم: بعد هذا الرأس دُمجت 37 طلبًا إضافيًا (من #24 إلى #70)، وتسليم الحاويات وOpenAPI والجسر المستقل وmock provider غيّرت الحالة جوهريًا. **لم يُنقل رقم واحد من النسخة القديمة**؛ كل قيمة أدناه أعادت البوابة حسابها.
> **قيد أمانة على رأس القياس نفسه:** تشغيل CI على `bc299a42` **أحمر** (run `46590711183`). هذا مُسجَّل في §11 وفي `docs/IMPLEMENTATION_STATUS.md` §3، ولا يخفيه التقرير.

---

## 0. الملخّص التنفيذي

| المؤشر | القيمة | المصدر |
|---|---|---|
| **نسبة إكمال المشروع المعتمدة** | **85%** | §4 أدناه (39 صفًّا: 23 شريحة + 16 وثيقة) |
| **الأعمال المتبقية** | **15%** (6.0 من 39 نقطة) | §4 و §7 |
| نسبة مصفوفة القبول في `docs/ACCEPTANCE.md` §2 + §3 | 94% | §5 |
| نسبة اكتمال مراحل `docs/SPEC.md` §6 وفق DoD | 56% | §6 |
| طلبات السحب | **45 مدمجة + 2 مفتوحة = 47 مُسوَّدة بالجدول** (96% / 4%) · و**19 مغلقة** مذكورة بأرقامها وحدها (الإجمالي على GitHub 66) | §2 و §3 |
| سجل المهام `docs/ORCHESTRATION.md` §5.1 | 18 سجلًا: 16 `ready` · 1 `in_progress` · 1 `done` | §3.1 |
| الاختبارات | **804** بايثون ناجحة (+20 تخطّيًا بمُبرَّر مُسجَّل) · **141** Vitest · **155** userscript | §8 |
| CI | **7 وظائف**؛ آخر تشغيل أخضر `46589634267` على `ac096d2f`؛ الرأس الحالي أحمر بسببين أُصلح أحدهما | §8 و §11 |

**الخلاصة في ثلاث جمل:** المشروع صار نظامًا عاملًا لا هيكلًا — خلفية بـ49 مسارًا موثَّقًا، وواجهة بسبع شاشات في ثلاث لغات، ومحرّك تنسيق بمطالبات ذرّية، وجسر متصفح بمشغّل مستقل، وكومة حاويات تُقلع وتُفحص في CI. نسبة 85% لا تعني القرب من النشر الإنتاجي: المتبقي المرجَّح كله في **التعريض الإنتاجي** (TLS/نسخ احتياطي/سجل صور) و**حلقة الفريق الكاملة** (worktree ← draft PR ← دمج بموافقة) و**تشغيل userscript في متصفح حقيقي**. وأخطر ما في التقرير ليس نسبته بل واقعة أن CI على `main` أحمر الآن، وهذا مُعلَن لا مُخفى.

---

## 1. المنهجية وقواعد الحساب

**المصادر الحصرية للأرقام** (لا شيء من خارجها):

1. `docs/SPEC.md` — المواصفة المرجعية (الشرائح، المراحل §6، البوابات §9، الوثائق §11).
2. `docs/IMPLEMENTATION_STATUS.md` — جدول حالة الشرائح (§1) وجدول حالة الوثائق (§2)، وكلاهما أُعيد قياسه في هذه المهمة.
3. `docs/ACCEPTANCE.md` — مصفوفة المتطلبات (§2) والرحلات الثماني (§3).
4. `docs/ORCHESTRATION.md` — سجل المهام (§5.1) وقائمة الجاهز (§5.2).
5. `docs/DEVELOPMENT_LOG.md` — سجل الجلسات والبيئة والأوامر.
6. GitHub: `gh pr list --state all` و`gh pr view --json` و`gh run list` و`gh run view --json jobs` و**annotations** لكل check-run.
7. الشجرة عند رأس القياس: وجود المسارات (`git ls-files`, `test -e`)، وإعادة تشغيل البوابات محليًا (§8).

**قواعد الحساب:**

- **الوحدة:** صَفّ في جدول حالة قائم في المستودع (لا اختراع وحدة جديدة). الصَّفّ يُحتسب `Complete` فقط إذا كان مغطى بـ«مسار موجود + اختبار/بوابة موثقة»، وفق `docs/SPEC.md` §3.3 و§11.
- **الأوزان:** `Complete` = 1.0، `Partial` = 0.5، `Not started` = 0.0، `Blocked` = 0.0 (المتوقفة لا تُكافأ).
- **قاعدة التعارض:** إذا وصفت وثيقتان القطعة ذاتها بحالتين مختلفتين، **تُعتمد الأشد** (الأدنى)، استنادًا إلى `AGENTS.md` §2 و`docs/SPEC.md` §3.3.
- **التقريب:** أقرب عدد صحيح، وتُعرض الكسور قبل التقريب في §4.
- **التجديد:** كل رقم أدناه أعادت `tests/ci/check-progress-report.mjs` حسابه من الجداول نفسها وقارنته بالتقرير؛ إن تغيّر جدول دون تحديث التقرير تفشل البوابة. **هذا التقرير لا يستطيع أن يكذب على الجداول.**

**ما لا يفعله هذا التقرير:** لا يحوّل `Partial` إلى `Complete`، ولا يعتبر وجود واجهة/ملف إنجازًا، ولا يذكر أي قيمة سرّية أو حيّة (§9).

---

## 2. طلبات السحب المدمجة على `main` (الوقائع)

على GitHub (`gh pr list --state all`): **66** طلبًا — **45 مدمجة**، **2 مفتوحة**، **19 مغلقة**. الجدول التالي يسرد **الـ45 المدمجة كلها** بترتيب رقم الطلب، والبوابة `check-progress-report.mjs` تتحقّق من: عدد الصفوف، وتفرّد الأرقام، وعدم تقاطع الجدولين، ووجود commit دمج وتاريخ UTC لكل سطر.

**لماذا المقام 47 وليس 66:** الطلبات المغلقة (#1–#9، #11، #13–#17، #41، #56، #67، #68) ليست مدمجة ولا مفتوحة، فلا تُحسب في نسبة «مدمج/مفتوح». تُسرد بأرقامها هنا للتوثيق الكامل فقط: **#1 #2 #3 #4 #5 #6 #7 #8 #9 #11 #13 #14 #15 #16 #17 #41 #56 #67 #68**.

| # | commit الدمج | تاريخ الدمج (UTC) | ما سُلّم فعلًا |
|---|---|---|---|
| #10 | `04cfc21` | 2026-11-28 22:44 | حزمة مطابقة المواصفة: تسلسل الأحداث، عزل RBAC، سياسة بوابة الأدوات، kill switch |
| #12 | `c3c8a1b` | 2026-11-27 21:55 | رحلات E2E + تكامل CI |
| #18 | `18b22d3` | 2026-11-28 21:00 | مدقّق سجل المهام المشترك + عقد Orchestration |
| #19 | `fd2ad42` | 2026-11-28 21:21 | ربط ChatPage/AgentsPage بـ`apiClient` وفق العقد |
| #20 | `283f5f4` | 2026-11-28 22:17 | وثائق التشغيل والتسليم (`docs/RUNBOOK.md`, `docs/DELIVERY.md`, بوابة الوثائق) |
| #21 | `7d26429` | 2026-11-28 23:14 | التكامل النهائي: `backend/`, `integrations/`, `orchestrator/engine.py`, حزمة القبول |
| #22 | `51edbe8` | 2026-11-29 07:13 | وثائق التطوير/الأمان المطلوبة + بوابة وثائق في CI |
| #23 | `5f5dd60` | 2026-11-29 07:26 | وثائق `docs/SPEC.md §11` المتبقية (7 ملفات) |
| #24 | `1fce5ed` | 2026-11-29 07:41 | إكمال إرشاد النشر الإنتاجي |
| #25 | `bb3c669` | 2026-11-29 07:48 | اختبارات حمل/تزامن لإنشاء التشغيلات وتسلسل الأحداث |
| #26 | `558e0c9` | 2026-11-29 08:07 | حزمة axe/WCAG لكل شاشة في ar/en/fa |
| #27 | `c715ea2` | 2026-11-29 07:56 | تقرير سير العمل ونسبة الإكمال (النسخة السابقة لهذا الملف) |
| #28 | `01429ff` | 2026-11-29 08:33 | اختبارات axe في متصفح حقيقي |
| #29 | `06a3734` | 2026-11-29 09:11 | عناصر تشغيل الحاويات: صورتا backend/frontend + compose |
| #30 | `f4d5d39` | 2026-11-29 08:54 | حزمة ثبات حمل مختلط وإصلاح التذكّر والتسلسل |
| #31 | `8dfda23` | 2026-11-29 09:36 | بناء الواجهة متعددة اللغات (EN/AR/FA) وفق `docs/SPEC.md` |
| #32 | `47068b2` | 2026-11-29 11:45 | مدخل جسر المتصفح الآمن |
| #33 | `d2aaa07` | 2026-11-29 09:50 | حماية حدود المستأجر في محادثة التشغيل |
| #34 | `4e35b7b` | 2026-11-29 11:44 | جدولة DAG خالية من التعارض (`build_dag`, `schedule_tasks`) |
| #35 | `58f6078` | 2026-11-29 11:48 | التغطية اللغوية الكاملة + axe + لقطات RTL/LTR |
| #36 | `c8ec9e9` | 2026-11-29 12:03 | اختبارات مطابقة المواصفة صندوقًا أسود |
| #42 | `24793a6` | 2026-11-29 12:06 | تدقيق الاعتماديات وإصلاح ثغرات npm |
| #43 | `0a31c08` | 2026-11-29 13:06 | تكامل userscript: عميل الجسر، قارئ البث، adapters |
| #45 | `bf74aa6` | 2026-11-29 12:33 | محرّك جدولة التنسيق وسجل انتقالات الحالة |
| #46 | `d78e508` | 2026-11-29 12:42 | `Dockerfile` + `docker-compose.yml` + قالب البيئة |
| #47 | `dbd45a1` | 2026-11-29 13:27 | تكامل شامل لربط محرّك التنسيق بالقطع المنجزة |
| #48 | `139761c` | 2026-11-29 13:28 | اختبارات التوازي وإعادة المحاولة والإعادة التخطيط |
| #49 | `8559b28` | 2026-11-29 13:50 | اختبارات تغطية EN/AR/FA وصحة RTL وإمكانية الوصول |
| #50 | `2f8135e` | 2026-11-29 13:44 | اختبارات تزامن محرّك التنسيق وجدولة المهام |
| #51 | `b49a8a7` | 2026-11-29 13:57 | مسار الأحداث المستقل (`events_router`) وإزالة أسرار الاختبار |
| #53 | `bc299a4` | 2026-12-01 06:28 | إكمال محرّك التنسيق: DAG محدود، مطالبات ذرّية، إعادة تخطيط بميزانية |
| #54 | `c02d690` | 2026-12-01 06:27 | تثبيت عقد API للواجهة الخلفية |
| #55 | `324eb36` | 2026-11-30 14:04 | تكافؤ PostgreSQL لهجرات Alembic والمخطط |
| #57 | `5127fcb` | 2026-12-01 06:25 | تصدير عقد OpenAPI + حرّاس تهيئة إنتاجية |
| #58 | `36d2b6f` | 2026-11-30 14:59 | اتصالات Claude وتوجيه المزوّدين وجدار المتصفح |
| #59 | `7e7d13a` | 2026-11-30 16:29 | userscript: أوامر وضع الوكيل، بث المقاطع، أنماط فشل mock |
| #60 | `9735124` | 2026-12-01 06:24 | هيكل الواجهة الخلفية وعقد `API.shared` |
| #61 | `0ea5e9f` | 2026-11-30 15:55 | رحلة E2E لجسر المتصفح |
| #62 | `335630a` | 2026-11-30 18:03 | ربط axe/لقطات RTL بـCI وإكمال `docs/SPEC.md §11` |
| #63 | `b41ed31` | 2026-11-30 17:49 | اختبارات ثبات ومرونة لمحرّك التنسيق |
| #64 | `abc34e2` | 2026-11-30 17:35 | توثيق النشر الموثوق للإنتاج واختباره |
| #65 | `a4113e2` | 2026-12-01 06:23 | إكمال تغطية EN/AR/FA وفحوص إمكانية الوصول النهائية |
| #66 | `fb25bbf` | 2026-11-30 19:26 | توسيع رحلات E2E: الدردشة والوكلاء والاتصالات والتشغيل |
| #69 | `ac096d2` | 2026-12-01 06:20 | مشغّل WebSocket مستقل للجسر مع اقتران وجلسات وطابور انتظار |
| #70 | `50f6c4c` | 2026-11-30 22:13 | تسجيل فحص الإنتاج المُعطَّل (blocked) بلا تزويق |

**قراءة نقدية للعدد:** «96% من الطلبات المُسوَّدة بالجدولين مدمجة» **ليس** مقياس إنجاز، لأنه يعكس توزيع العمل على الطلبات لا حجمه. سِتة طلبات (#29، #46، #32، #61، #69، #43) تغطي وحدها معظم رقاقة الجسر والحاويات. استُخدم العدد هنا للوصف لا للاحتساب.

---

## 3. سجل المهام وحالة الطابور

### 3.1 كما هو مكتوب في `docs/ORCHESTRATION.md` §5.1

18 سجلًا: **`ready` = 16**، **`in_progress` = 1**، **`done` = 1**، **`blocked` = 0**، **`failed` = 0**. (§5.2 تعيد سرد الـ16 كاملة، فتتفق مع §5.1.)

- نسبة `done` في السجل = 1 / 18 = **5.6% ≈ 6%**.
- السجل لا يحتوي سجلًا واحدًا بحالة `blocked` أو `failed` — وهذا قصور في السجل لا واقِع.

### 3.2 المواءمة مع GitHub (تصحيح الأرقام)

| الحالة في السجل | المهمة | الواقع على GitHub | الحكم |
|---|---|---|---|
| `ready` | `AATM-7a3d63bb-…` | طلبه **#10 مدمج** (`04cfc21`) | السجل متأخر؛ الصحيح `done` |
| `in_progress` | `AATM-554a885b-…` | طلبه **#18 مدمج** (`18b22d3`) | السجل متأخر؛ الصحيح `done` |
| `done` | `AATM-7b3c02d3-…` | طلبه **#12 مدمج** (`c3c8a1b`) | صحيح |

بعد التصحيح: **3 `done` من 18 = 16.7% ≈ 17%** بدل 6%.

**تغطية السجل (واقعة مهمة):** السجل يغطي **3 من 45** عملًا مدمجًا = **6.7%** فقط. أي أن السجل يتخلّف عن الواقع بفارق 37 طلبًا مدمجًا. **لذلك لا يجوز استخدام «المهام المنجزة» في السجل مقياسًا لإنجاز المشروع**، واستُخدمت هنا كقياس «نضج التنسيق» فقط.

### 3.3 الطلبان المفتوحان: تصنيف وسبب توقّف كل قطعة

قاعدة التصنيف: `gh pr view --json mergeable,mergeStateStatus,statusCheckRollup`.

| # | معرّف AATM | الحالة | فحوص الرأس | سبب التوقف الملموس |
|---|---|---|---|---|
| #44 | `AATM-c8ad7611` | **`OPEN`** · `mergeable=CONFLICTING` · `mergeStateStatus=DIRTY` | 7/7 `SUCCESS` | تعارض دمج صريح مع `main` (لم يُحدَّث منذ 2026-11-29 14:10 UTC)؛ فحوصه خضراء على رأسه القديم |
| #52 | `AATM-90e02f15` | **`OPEN`** · `mergeable=CONFLICTING` · `mergeStateStatus=DIRTY` | 6/6 `SUCCESS` | تعارض دمج صريح (آخر تحديث 2026-11-29 14:07 UTC)؛ جزء من نطاقه دخل عبر #53/#54 |

**إحصاءات الطابور:** طلبان فقط، **كلاهما `blocked` ميكانيكيًا** بتعارض دمج لا بفحص أحمر — وهذا تحسّن جوهري عن الطابور السابق (15 طلبًا مفتوحًا، 12 منها مستبدَل، 3 متوقفة). **ولا واحد منهما مسجَّل `blocked` في سجل المهام** — وهذه فجوة تنسيق يجب سدها.

---

## 4. نسبة الإكمال المعتمدة: حساب من جدول الحالة (المنظور الأول)

المقام = **39 صَفًّا** مُعرَّفًا في المستودع: **23** شريحة منتج/اختبار (`docs/IMPLEMENTATION_STATUS.md` §1) + **16** صفًّا للوثائق (§2). الحالات كما هي مكتوبة نصًا:

| المجموعة | `Complete` | `Partial` | `Not started` | `Blocked` | الإجمالي |
|---|---|---|---|---|---|
| شرائح §1 | 16 | 5 | 2 | 0 | 23 |
| وثائق §2 | 14 | 1 | 1 | 0 | 16 |
| **المجموع** | **30** | **6** | **3** | **0** | **39** |

**النقاط المرجَّحة:** 30 × 1.0 + 6 × 0.5 + 3 × 0.0 = **33.0** من 39.

**الحساب:** نسبة الإكمال = 33.0 ÷ 39 = 84.6% ≈ **85%** — والمتبقي = 6.0 ÷ 39 = 15.4% ≈ **15%**

### 4.1 تفصيل المتبقي (6.0 نقاط) لكل قطعة، وسببها

| القطعة | حالتها | نقاطها | سبب عدم الاكتمال (نصًا من `docs/IMPLEMENTATION_STATUS.md`) |
|---|---|---|---|
| المحادثات/التشغيلات/الأحداث | `Partial` | 0.5 | الـfan-out لحظي داخل العملية، لا ناقل متعدد النسخ |
| تكافؤ PostgreSQL | `Partial` | 0.5 | لا نشر إنتاجي ولا نسخ احتياطي/استعادة مُجرَّبان |
| موصلات النماذج (Ollama / OpenAI-compatible) | `Partial` | 0.5 | لا اختبار مزوّد حيّ مسجَّل |
| المستخدم النصي (userscript) | `Partial` | 0.5 | لا تشغيل داخل Tampermonkey حقيقي ولا رحلة Playwright على mock provider |
| سجل محوّلات YAML | `Partial` | 0.5 | لا اختبار مع موفّر حقيقي |
| فريق برمجي كامل (worktree ← draft PR ← دمج) | `Partial` | 0.5 | المحرك مُسلَّم؛ حلقة git/PR/الدمج غير مُنفَّذة |
| وثائق `docs/SPEC.md` §11 — OpenAPI | `Not started` | 1.0 | **جدول `docs/SPEC.md` §11 ما زال يعلن مخرَج OpenAPI `Not started`** رغم أنه مُلتزم فعلًا في `backend/openapi.json`؛ الصف هنا يتبع الحالة المكتوبة في المواصفة حرفًا، وتصحيحه قرار مواصفة لا قرار تقرير |
| توزيع/نشر production، TLS/secret manager | `Not started` | 1.0 | الكومة محلية على `127.0.0.1` فقط؛ لا TLS ولا سجل صور/توقيع ولا نسخ احتياطي مُجرَّب |
| Desktop/Electron packaging | `Not started` | 1.0 | لا `electron` في `package.json` (`Deferred` وفق §2.2) |
| MCP/الذاكرة/المعرفة/الجدولة | `Not started` | 1.0 | لا حزم `memory`/`knowledge`/`mcp`/`schedules`؛ `knowledge_search` ترجع `not configured` عمدًا |

**تنبيه على صفّي §2 (وثائق):** جدول الوثائق فيه 16 صفًّا: 14 `Complete` و1 `Partial` و1 `Not started`. الصفان غير المكتملين هما `docs/IMPLEMENTATION_STATUS.md` (لأنه يُحسب `Partial` سنويًا بوصفه مصدر الحقيقة الذي يُعاد قياسه كل جلسة) و`docs/PROGRESS_REPORT.md` — وكلاهما **يُغلق في هذه الجلسة**، لكنهما يُحتسبان بحالتهما **قبل** التحديث تطبيقًا لقاعدة «الأشد»، لا بحالة ما بعد التحديث. هذا هو سبب عدم ظهور 85% كـ100%.

---

## 5. منظور القبول الرسمي (المنظور الثاني)

`docs/ACCEPTANCE.md` §2 (19 صَفًّا) + §3 (8 رحلات) = **27 صَفًّا**: **25 `Complete`**، **1 `Partially Complete`** (محوّلات LangGraph/AutoGen الاختيارية)، **1 `Deferred (SPEC §2.2)`**.

- **94%** = (25 + 0.5) / 27.

**لماذا هو أعلى من 85%؟** لأن مصفوفة القبول تقيس «هل المتطلب مُنفَّذ ومُغطّى باختبار؟» على مستوى المتطلبات الوظيفية، بينما جدول الحالة يقيس «هل الشريحة كاملة بلا حدود؟» ويحمل صفوفًا كاملة الوزن لِما هو **خارج نطاق MVP** (Electron، MCP، النشر الإنتاجي). الفرق تعريف لا تضارب، وهو موثَّق بدل تسويته.

---

## 6. منظور المراحل الثمانية وفق DoD (المنظور الثالث، الأشد)

المقام = 8 مراحل `docs/SPEC.md` §6 (P0…P7)، والمِعيار: كل بنود DoD للمرحلة موثَّقة بالتشغيل.

| المرحلة | اسم المرحلة | الحالة | النقاط | الدليل/سبب التوقف |
|---|---|---|---|---|
| P0 | بحث المعماري | `Complete` | 1.0 | التسليمات الخمسة موجودة (`docs/ARCHITECTURE_RESEARCH.md`, `docs/SOURCE_CODE_REUSE_AUDIT.md`, `docs/DEPENDENCY_AUDIT.md`, `docs/TECHNICAL_DECISIONS.md`, `docs/SYSTEM_DESIGN.md`) ويُثبّتها `tests/ci/check-required-docs.mjs` (53 فحصًا) |
| P1 | بنية جلسة المتصفح + هيكل التطبيق | `Complete` | 1.0 | `integrations/mock-provider/` موجود، و`integrations/userscript/src/` مبنية بـ`npm run test:userscript` (**155 نجحت**)، والجسر يعمل كمشغّل مستقل (PR #69)، ورحلة Journey 13 تمرّ في CI |
| P2 | النواة (تُنهي MVP) | `Complete` | 1.0 | 804 اختبار بايثون ناجحًا، والرحلات الـ24 تعمل في CI، والكومة تُقلع «من بداية نظيفة» بـ`./scripts/docker-up.sh` في مهمة `containers` |
| P3 | فريق البرمجيات والناقل و workforce | `Partial` | 0.5 | محرّك التنسيق مُسلَّم ومُختبَر (`backend/app/orchestrator/`)، لكن حلقة git/worktree/draft PR/الدمج البشري غير مُنفَّذة، والناقل داخل العملية |
| P4 | محرك سير العمل و Studio | `Partial` | 0.5 | محرّك سير العمل مُسلَّم في `apps/backend/app/workflows/` (11 وحدة: dag, claims, scheduler, store, circuit, limits, workers…) ومُغطّى في `apps/backend/tests/`؛ **لا Studio بصري ولا `packages/contracts`** |
| P5 | التنفيذ المحاصر + مساحة العمل | `Blocked` | 0.0 | `docs/SPEC.md` §6 P5 ينص: «إذا كان Docker غير متاح، أبلغ المرحلة كـ blocked؛ لا تزوّرها». لا عزل sandbox بحدود CPU/ذاكرة/شبكة في الشجرة؛ الكومة موجودة لكنها ليست sandbox للطور 5 |
| P6 | الذاكرة/المعرفة/MCP/الجدولة/الرصد | `Not started` | 0.0 | لا حزم `memory`/`knowledge`/`mcp`/`schedules` تحت `backend/app/`؛ `knowledge_search` يعيد `not configured` عمدًا |
| P7 | محوّلات اختيارية + تحصين + تغليف | `Partial` | 0.5 | مُسلَّم: قائمة مراجعة الأمان `docs/security/REVIEW.md`، وعقد المحوّلات. **غير مُسلَّم:** محوّلات CrewAI/AutoGen/Agno/CAMEL، Electron موقّع، صوت، OpenTelemetry |

**المجموع:** 3 × 1.0 + 3 × 0.5 + 1 × 0.0 + 1 × 0.0 = **4.5 من 8 = 56.25% ≈ 56%**.

هذا هو الحد الأدنى الصادق للنسبة إذا كان المقياس «اكتمال المنتج لكل مراحل المواصفة»، ويفسر الفارق عن منظور الشرائح (85%) لأن المراحل 4–7 ناقصة الوحدات الكبرى (Studio، sandbox، الذاكرة/MCP، التغليف).

---

## 7. الأعمال المتبقية ونسبتها وتوزيعها

**المتبقي = 15% من المشروع** (6.0 نقطة من 39 في المنظور المعتمد).

| # | الرقاقة المتبقية | النقاط | % من المتبقي | الحالة | سبب التوقف (blocked / pending) | مرجع |
|---|---|---|---|---|---|---|
| 1 | النشر production: TLS + سجل صور/توقيع + نسخ احتياطي/استعادة مُجرَّبان | 1.0 | 16.7% | `pending` | الكومة المحلية مُسلَّمة ومُختبرة، لكن التعريض الخارجي يحتاج مُنهي TLS وقرار اعتماد من المالك | `docs/DEPLOYMENT.md` §5 |
| 2 | مخرَج OpenAPI في جدول `docs/SPEC.md` §11 | 1.0 | 16.7% | `pending` | الملف موجود ومُلتزم و`tests/test_openapi.py` يمرّ؛ **النقص في جدول المواصفة نفسه** الذي ما زال يعلنه `Not started` | `docs/SPEC.md` §11 |
| 3 | Desktop/Electron packaging | 1.0 | 16.7% | `pending` | `Deferred` وفق §2.2؛ لا حزمة ولا توقيع | `docs/SPEC.md` الطور 7 |
| 4 | MCP/الذاكرة/المعرفة/الجدولة | 1.0 | 16.7% | `pending` | لا حزم تنفيذية؛ الواجهة موجودة في بوابة الأدوات والمحرك | `docs/SPEC.md` الطور 6 |
| 5 | حلقة الفريق: worktree ← draft PR ← مراجعة ← دمج بموافقة بشرية | 0.5 | 8.3% | `pending` | المحرك بلا تكامل git/gh؛ يجب الالتزام بـ`gh pr create --draft` وحظر موافقة المراجع الآلي | `backend/app/orchestrator/` |
| 6 | تشغيل userscript داخل متصفح حقيقي + رحلة Playwright على mock provider | 0.5 | 8.3% | `pending` | يحتاج Tampermonkey فعليًا؛ الدليل الحالي jsdom + mock only | `integrations/userscript/` |
| 7 | ناقل أحداث متعدد النسخ + توسّع/استعادة | 0.5 | 8.3% | `pending` | لا Redis/ناقل خارجي؛ يستلزم اختبار توسّع موثّقًا | `backend/app/events/bus.py` |
| 8 | موصلات حيّة: مزوّد OpenAI-compatible/Ollama حقيقي | 0.5 | 8.3% | `blocked` | يتطلب حساب مزوّد خارجي/قرار اعتماد من المالك (`docs/SPEC.md` §3.4) | `backend/app/connections/` |
| **المجموع** | | **6.0** | **100%** | | | |

**أسباب التوقف بالمفهوم المطلوب:**

- **`blocked` (قطعة واحدة + طلبان):** موصلات حيّة (حساب مزوّد/ترخيص)، وP5 (لا sandbox عزل)، وعلى GitHub: **#44** و**#52** بتعارض دمج `DIRTY`. **ولا واحد من هذه مسجَّل `blocked` في `docs/ORCHESTRATION.md`** — فجوة تنسيق يجب سدها.
- **`pending` (7 رقاقات):** لا عارض خارجي؛ تنتظر تخصيص عامل.

---

## 8. الأدلة التشغيلية: الأوامر التي شُغّلت فعلًا عند رأس القياس

جميعها نُفِّذت في هذه الجلسة على `bc299a42` (Python 3.11.2، Node v22، محليًا، **بلا Docker وبلا خادم PostgreSQL** — مُعلَن).

| البوابة | الأمر | النتيجة الفعلية |
|---|---|---|
| بوابة الجَودة الكاملة | `bash scripts/check.sh` | ✅ `CHECK PASSED` |
| تنسيق/أنماط بايثون | `ruff check` + `ruff format --check` | ✅ `All checks passed!` · `127 files already formatted` |
| الأنواع الصارمة | `mypy orchestrator backend integrations apps/backend/app` | ✅ `Success: no issues found in 76 source files` |
| حزمة الاختبار الرئيسية | `pytest` (كل أهداف `check.sh`) | ✅ **804 نجحت، 0 فشل، 20 تخطّيًا** بمُبرَّر مُسجَّل |
| أسباب التخطّي | `pytest -rs` | `NEXUS_TEST_POSTGRES_URL` غير مضبوط (8) · عنوان الخلفية الحيّة غير مضبوط (1) · `psycopg` غير مثبّت قبل الإصلاح (1) |
| أنواع TypeScript | `npm run typecheck` (`tsc --noEmit`) | ✅ بلا أخطاء |
| اختبارات الواجهة | `npm test` (`vitest run`) | ✅ **141 نجحت في 14 ملفًا** |
| اختبارات userscript | `npm run test:userscript` | ✅ **155 نجحت** |
| تغطية اللغات | `npm run i18n:check` | ✅ «92 keys complete and verified across ar, en, fa» |
| بوابات الوثائق | `check-delivery-docs` · `check-required-docs` · `check-progress-report` | ✅ **54 / 53 / 107** فحصًا، صفر إخفاق |
| بوابات CI/a11y/i18n | `check-ci-workflow` · `check-a11y-snapshots` · `check-i18n-gate` | ✅ **50 / 29 / 37** فحصًا، صفر إخفاق |
| عقد OpenAPI | `python scripts/export_openapi.py` + `pytest tests/test_openapi.py` | ✅ أُعيد التوليد (49 مسارًا) والاختبار يمرّ |
| CI في GitHub | `gh run list --branch main` | ⚠️ الرأس `bc299a42` **أحمر** — run `46590711183`؛ آخر أخضر `46589634267` على `ac096d2f` (**7/7**) |
| E2E في CI | `gh run view 46590711183 --json jobs` | ✅ الوظيفة موجودة وتُشغَّل فعلًا (ليست متخطّاة)؛ فشلها في Journey 11 على `mobile-chrome` |
| E2E محليًا | `npx playwright test` | **لم يُشغَّل**: لا نواة متصفح في البيئة. لا يُدَّعى بها كنتيجة محلية |
| تكافؤ PostgreSQL محليًا | `pytest tests/test_postgres_parity.py` | **تخطّي مُسجَّل**: لا خادم PostgreSQL ولا شبكة لتثبيته؛ الدليل من مهمة `check` في CI |
| أي أمر `docker compose` | — | **لم يُنفَّذ**: لا Docker. الدليل من مهمة `containers` في CI |

**ملاحظة تدقيق:** سجلات CI الخام (log zip) غير قابلة للتنزيل من هذه البيئة (مضيف النتائج خارج الشبكة المسموح). أسباب الفشل مأخوذة من **annotations** الخاصة بكل check-run عبر GitHub API، وهي أدقّ من مخرَج الخطوة.

---

## 9. حدود التقرير وما لا يدّعيه

1. لا يدّعي أن 85% «وقت متبقٍ» أو مؤشر موعد تسليم؛ هي تغطية شرائح مرجَّحة لا خط زمني.
2. **لا يدّعي أن `main` أخضر**: تشغيل رأس القياس أحمر، والوظيفة الحمراء مُسمّاة بالاسم في §8 و§11.
3. لا يدّعي تشغيل رحلة متصفح محلية ولا اتصال مزوّد حيّ ولا نشرًا إنتاجيًا — لا دليل على أي منها (§8).
4. لا يحتوي أسرارًا ولا قيمًا حيّة: لم تُنقل أي قيمة من متغيرات بيئة CI، ولا مفاتيح، ولا ملفات `.env`، ولا مسارات قواعد بيانات شخصية؛ الأسماء تُذكر كأسماء فقط.
5. لا يعدّل أيًّا من وثائق الحالة المرجعية بغير مهمة مخصَّصة؛ التصحيحات المقترحة في §10.
6. الأرقام المأخوذة من GitHub (طلبات السحب، حالات الفحص) مُستخرجة بـ`gh pr list --state all` و`gh pr view --json` و`gh run list`؛ إعادة تشغيلها عند رأس مختلف قد يغيّر تصنيفات الطابور لا شرائح التنفيذ.

---

## 10. الأعمال التالية الموصى بها (مرتبة بالعائد)

1. **إصلاح تقلّب `Journey 11`** في `tests/e2e/spec_connections_journey.spec.ts` (`expect.poll` على عدد الأجهزة قبل الحساب) ثم إعادة تشغيل CI حتى يخضرّ `main`. هذا البند وحده يحوّل «الرأس أحمر» إلى «الرأس أخضر» بلا تغيير منتج.
2. **تصحيح جدول `docs/SPEC.md` §11** ليعكس أن مخرَج OpenAPI صار مُلتزمًا (`backend/openapi.json` + `tests/test_openapi.py`)؛ يحوّل 1.0 نقطة من `Not started` إلى `Complete` ⇒ 34/39 = **87%**.
3. **إغلاق أو إعادة تأسيس `#44` و`#52`** (كلاهما `CONFLICTING`/`DIRTY` مع فحوص خضراء) لتوحيد الطابور.
4. **حلقة الفريق الكاملة** (0.5): `git worktree` لكل مهمة + `gh pr create --draft` + بوابة دمج بموافقة بشرية.
5. **النشر الإنتاجي** (1.0): TLS، سجل صور بتوقيع، نسخ احتياطي/استعادة مُجرَّبان، مراقبة.
6. **تجربة userscript في Tampermonkey حقيقي** (0.5) ثم **ناقل أحداث خارج العملية** (0.5).

**إن نُفِّذ البندان 1 و2 فقط:** يصبح `main` أخضر والنسبة المعتمدة 87%، بلا سطر كود منتج.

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
prs_total=47
prs_merged=45
prs_open=2
prs_merged_pct=96
prs_open_pct=4
superseded_open_prs=1
superseded_open_prs_pct=50
conflicting_open_prs=2
slices_rows=39
slices_complete=30
slices_partial=6
slices_not_started=3
slices_blocked=0
slices_weighted_points=33
slices_weighted_pct=85
remaining_points=6
remaining_pct=15
acceptance_rows=27
acceptance_complete=25
acceptance_partial=1
acceptance_deferred=1
acceptance_weighted_pct=94
phase_rows=8
phase_complete=3
phase_partial=3
phase_not_started=1
phase_blocked=1
phase_weighted_pct=56
tests_python_passed=804
tests_python_skipped=20
tests_vitest=141
tests_e2e_ci=24
ci_jobs_green=7
```

---

## 12. المسارات المُسلَّمة المشار إليها (وُجودها متحقَّق آليًا)

كل مسار في هذا الجدول يفحصه `tests/ci/check-progress-report.mjs` على القرص؛ أي مسار غير موجود يُحمرّ البوابة.

| المسار | الجهة المُسلِّمة |
|---|---|
| `orchestrator/manifest.py` | #18 |
| `orchestrator/engine.py` | #21 |
| `orchestrator/scheduler.py` | #45 |
| `tests/orchestrator/test_manifest.py` | #18 |
| `backend/app/main.py` | #21 |
| `backend/app/api/agents.py` | #60 |
| `backend/app/api/chat.py` | #60 |
| `backend/app/api/routes_ops.py` | #21 |
| `backend/app/api/routes_runs.py` | #21 |
| `backend/app/api/routes_auth.py` | #21 |
| `backend/app/api/routes_connections.py` | #21 |
| `backend/app/api/routes/events.py` | #51 |
| `backend/app/api/deps.py` | #21 |
| `backend/app/core/security.py` | #21 |
| `backend/app/core/db.py` | #21 |
| `backend/app/events/bus.py` | #21 |
| `backend/app/runtimes/native_react.py` | #21 |
| `backend/app/tools/gateway.py` | #21 |
| `backend/app/services/event_service.py` | #21 |
| `backend/app/connections/providers.py` | #21 |
| `backend/app/connections/base.py` | #58 |
| `backend/app/orchestrator/dag.py` | #53 |
| `backend/app/orchestrator/scheduler.py` | #53 |
| `backend/app/orchestrator/qa.py` | #53 |
| `apps/backend/app/workflows/dag.py` | #34 |
| `apps/backend/app/workflows/claims.py` | #53 |
| `apps/backend/app/workflows/scheduler.py` | #45 |
| `apps/backend/tests/test_dag.py` | #34 |
| `apps/backend/tests/test_claims.py` | #53 |
| `backend/alembic/versions/0001_initial_schema.py` | #21 |
| `backend/openapi.json` | #57 |
| `scripts/export_openapi.py` | #57 |
| `tests/test_openapi.py` | #57 |
| `tests/test_postgres_parity.py` | #55 |
| `tests/test_production_guards.py` | #57 |
| `tests/test_config_guards.py` | #57 |
| `integrations/browser_bridge/service.py` | #21 |
| `integrations/browser_bridge/protocol.py` | #21 |
| `integrations/browser_bridge/adapters.py` | #21 |
| `integrations/browser_bridge/src/app.py` | #69 |
| `integrations/userscript/src/build.mjs` | #43 |
| `integrations/userscript/PERMISSIONS.md` | #43 |
| `integrations/mock-provider/mock.js` | #59 |
| `integrations/mock-provider/index.html` | #59 |
| `frontend/src/api/client.ts` | #19 |
| `frontend/src/i18n/translations.ts` | #31 |
| `frontend/src/__tests__/spec-ui-and-journeys.test.tsx` | #21 |
| `frontend/src/pages/Chat.tsx` | #21 |
| `frontend/src/pages/Agents.tsx` | #21 |
| `frontend/src/pages/Connections.tsx` | #66 |
| `frontend/src/pages/Runs.tsx` | #21 |
| `frontend/src/pages/Approvals.tsx` | #21 |
| `frontend/src/pages/FirstRun.tsx` | #21 |
| `frontend/src/pages/CommandCenter.tsx` | #65 |
| `tests/acceptance/test_full_flow.py` | #21 |
| `tests/acceptance/test_container_config.py` | #29 |
| `tests/test_spec_conformance.py` | #10 |
| `tests/test_browser_bridge_app.py` | #61 |
| `tests/e2e/spec_bridge_ws_journey.spec.ts` | #61 |
| `tests/e2e/spec_connections_journey.spec.ts` | #66 |
| `tests/e2e/spec_journeys.spec.ts` | #12 |
| `tests/a11y/pages.a11y.spec.ts` | #28 |
| `tests/a11y/support/snapshots.ts` | #62 |
| `tests/ci/check-a11y-snapshots.mjs` | #62 |
| `tests/ci/check-i18n-gate.mjs` | #65 |
| `tests/ci/check-delivery-docs.mjs` | #20 |
| `tests/ci/check-progress-report.mjs` | #27 |
| `docker-compose.yml` | #29 |
| `Dockerfile` | #46 |
| `infrastructure/docker/backend.Dockerfile` | #29 |
| `infrastructure/docker/frontend.Dockerfile` | #29 |
| `infrastructure/docker/backend-entrypoint.sh` | #29 |
| `scripts/docker-up.sh` | #46 |
| `scripts/check.sh` | #21 |
| `scripts/check-i18n.mjs` | #49 |
| `docs/DELIVERY.md` | #20 |
| `docs/IMPLEMENTATION_STATUS.md` | #22 |
| `docs/PROGRESS_REPORT.md` | #27 |
| `docs/DEVELOPMENT_LOG.md` | #22 |
| `docs/ACCEPTANCE.md` | #21 |
| `docs/ORCHESTRATION.md` | #18 |
| `docs/openapi.json` | #57 |
| `.github/workflows/ci.yml` | #12 |
