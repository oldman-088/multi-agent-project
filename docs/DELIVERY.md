# وثيقة التسليم — NEXUS AGENT OS / Delivery Document

> **تنبيه تحديث الحالة (2026-11-29):** هذه الوثيقة snapshot تاريخي للتسليم السابق، وتحتوي أرقامًا/مسارات حالة لم تعد تصف رأس الشجرة الحالية (منها ادعاء غياب backend). للحالة الراهنة استخدم `docs/IMPLEMENTATION_STATUS.md`؛ لتثبيت وتشغيل التطوير `docs/INSTALL.md`؛ وللنشر `docs/DEPLOYMENT.md`. لم تُصحح جميع جداول هذا التقرير التاريخي في هذه المهمة، فلا تعتمد أرقام §7 أو الحالات الواردة فيه كتقرير عن هذا الرأس.

| | |
|---|---|
| **المسار (Path)** | `docs/DELIVERY.md` |
| **المشروع** | `nexus-agent-os` (المستودع `oldman-088/multi-agent-project`) · الإصدار `0.1.0` |
| **المهمة** | `AATM-24930b64-b032-4d0c-aefe-0bc279492d99` — إتمام وثائق التسليم والتشغيل النهائي |
| **المنفّذ** | Worker 6 — General Engineer |
| **الأساس** | `fd2ad42bf4854d6557895413f3e97fee81d123bb` من `main` (= رأس `origin/main` لحظة التسليم) |
| **الفرع** | `arena/c73b66c2-multi-agent-project` → pull request مُسوَّدة إلى `main` |
| **الوثيقة الشقيقة** | `docs/RUNBOOK.md` (خطوات التشغيل والاشتراطات والتعامل مع الأعطال) |
| **نطاق التسليم** | شريحة الوثائق التشغيلية فوق ما هو مُسلَّم فعلًا؛ **لا تُعلن هذه الوثيقة ميزة لم تُبنَ** |

> **دليل العلامات:** `[pending]` = مذكور للمرجعية ولم يُسلَّم بعد في هذا المستودع. الحالات المعتمدة: **Complete** (مُنفَّذ + مُختبَر + يمرّ CI) · **Partial** (مُنفَّذ جزئيًا أو غير قابل للتشغيل لاعتماده على شريحة مُعلَّقة) · **Not started** · **Blocked**.

---

## 1. ملخّص التسليم (Executive summary)

تُسلَّم اليوم **وثيقتان تشغيليتان مُتحقَّق منهما آليًا** فوق نواة عاملة تتألف من شريحة الواجهة الأمامية، وعقدَين مبرمَجَين (REST وسجل المهام)، ومحرّك تدقيق سجل المهام، وبوابة جودة، وخط CI بأربع مهام. لا يُسلَّم في هذا الدفع أي كود إنتاجي جديد عدا فحص تعاقد الوثائق (`tests/ci/check-delivery-docs.mjs`) وتوسيع مُرشِّحَين `paths` في CI ليشملا `docs/**`.

حاصل الفحص النهائي (§7): **كل البوابات خضراء**، وادّعاءات الوثيقتين مطابقة للواقع ماديًا — وهذا هو بند القبول «تم فحص النشر النهائي ضد الوثائق ومرّ بنجاح».

| البند | العدد | الحالة |
|---|---|---|
| قطع مُسلَّمة (Complete) | 15 | ✅ |
| قطع جُزئية / غير قابلة للتشغيل (Partial) | 1 | ⚠️ |
| قطع غير مُسلَّمة في جدول §2 (Not started) | 1 | ⛔ |
| شرائح ووثائق مفقودة مُفصَّلة في §3.1 | 10 | ⛔ |
| مهام معلقة في سجل المهام | 16 `ready` + 1 `in_progress` (من 18) | انظر §3.3 |

---

## 2. القطع المنجزة (Delivered pieces)

كل سطر أدناه **فُحص بتشغيله**، لا بقراءته فقط.

| # | القطعة | المسارات | الدليل القابل للتكرار | الحالة |
|---|---|---|---|---|
| 1 | المواصفة المرجعية | `docs/SPEC.md` | مرجع على القراءة في كل بوابة؛ 768 سطرًا، §§0–14 + ملحق A | Complete |
| 2 | عقد واجهة API | `docs/API.md` | جدول 12 نقطة endpoint قابل للتحليل آليًا + `frontend/src/api/client-contract.test.ts` | Complete |
| 3 | عقد سجل المهام | `docs/ORCHESTRATION.md` | 8 قواعد تدقيق + مثالان يُتحقَّق منهما في `tests/orchestrator/test_manifest.py` | Complete |
| 4 | محرّك سجل المهام | `orchestrator/manifest.py` | `load_manifest`/`parse_manifest`/`ready_tasks` + `ManifestError` + كشف الدورات (Kahn) | Complete |
| 5 | اختبارات المحرّك والتعاقد | `tests/orchestrator/test_manifest.py` | `bash scripts/check.sh tests` → **46 passed** | Complete |
| 6 | شريحة الواجهة الأمامية | `frontend/src/App.tsx`, `frontend/src/pages/Chat.tsx`, `frontend/src/pages/Agents.tsx`, `frontend/src/styles.css` | 3 مسارات (`/`, `/chat`, `/agents`) بحالات loading/error حقيقية، و`frontend/index.html` بـ `lang="ar" dir="rtl"` | Complete |
| 7 | عميل API المُوثَّق (طبقة الشبكة الوحيدة) | `frontend/src/api/client.ts` | `API_ENDPOINTS` = جدول العقد حرفيًا؛ `ApiError`؛ `204` بلا جسم؛ تعبئة `{id}` مع `encodeURIComponent` | Complete |
| 8 | حراسة «لا شبكة خارج العميل» | `frontend/src/__tests__/no-direct-api-calls.test.ts` | يُحمِّر البناء على أي `fetch` داخل الصفحات — **مرّ** | Complete |
| 9 | بوابة الجودة | `scripts/check.sh`, `pyproject.toml` | `ruff check` + `ruff format --check` + `mypy` (strict) + `pytest`؛ يلتقط `.venv/bin/python` تلقائيًا | Complete |
| 10 | خط CI | `.github/workflows/ci.yml` | 4 مهام (`validate`, `typecheck`, `check`, `e2e`)، حرّاس `hashFiles` على الخطوات، انتظار صحة بـ 60 محاولة | Complete |
| 11 | مُدقّق تكوين CI | `tests/ci/check-ci-workflow.mjs` | `node tests/ci/check-ci-workflow.mjs` → **31 passed, 0 failed** (27 قائمة + 4 أُضيفت هنا لتثبيت بوابة الوثائق) | Complete + مُحدَّث |
| 12 | حزمة رحلات E2E | `tests/e2e/spec_journeys.spec.ts`, `playwright.config.ts` | 8 رحلات × مشروعَين (`chromium`, `mobile-chrome`)؛ **مكتوبة وغير قابلة للتنفيذ**: لا خلفية ولا متصفحات في بيئة التسليم | Partial |
| 13 | **كتاب التشغيل** | `docs/RUNBOOK.md` | 12 قسمًا: اشتراطات، تشغيل، منافذ، حاويات، خط النشر، E2E، 23 عطلًا موثَّقًا، مصفوفة إعادة تشغيل، سجل تحقّق، حدود التشغيل، مسار التصعيد | Complete — **هذا التسليم** |
| 14 | **وثيقة التسليم** | `docs/DELIVERY.md` | هذا الملف | Complete — **هذا التسليم** |
| 15 | **فحص تعاقد الوثائق التشغيلية** | `tests/ci/check-delivery-docs.mjs` | يفحص بنية الوثيقتين، وأوامر npm، ومساراتهما، وتوافقها مع `vite.config.ts`/`playwright.config.ts`/CI وتكوين الحاويات الفعلي | Complete — **هذا التسليم** |
| 16 | CI يعمل على `docs/**` وبوابة الوثائق فيه | `.github/workflows/ci.yml` (`on.push.paths`, `on.pull_request.paths`, خطوة في `validate`) | إضافة `docs/**` إلى المُرشِّحَين + خطوة `node tests/ci/check-delivery-docs.mjs` في `validate`؛ ويُثبِّتهما 4 فحوصات جديدة في `tests/ci/check-ci-workflow.mjs` | Complete — **هذا التسليم** |
| 17 | i18n ثنائي الاتجاه (ar/en/fa) و axe/RTL | — | مطلوب في `docs/SPEC.md §8.2`؛ لا `i18next` ولا حزم `axe`/`eslint` في `package.json` | Not started |

**أمانة الأرقام:** 46 (pytest) + 21 (vitest) + 31 (مُدقّق CI) + 60 (فحص الوثائق) = هذه هي كامل التغطية الآلية المُنفَّذة في §7. لا يوجد اختبار مُعطَّل، ولا رقم مبالغ فيه، ولا نتيجة منسوخة من تسليم سابق.

---

## 3. غير المُسلَّم (Explicitly not delivered)

### 3.1 شرائح مفقودة من المستودع (بناؤها لم تبدأ)

| القطعة | المسار المستهدف | الحالة | العائق |
|---|---|---|---|
| خلفية FastAPI + `/api/health` ونقاط العقد الـ12 | `backend/app/main.py` `[pending]` | Not started | لا مجلد `backend/`؛ مهمة `AATM-e7410b2b` ما زالت `ready` |
| الترحيلات وطبقة البيانات | `backend/alembic.ini` `[pending]` | Not started | يعتمد على شريحة الخلفية |
| الجسر المحلي للمتصفح + القران | `integrations/browser-bridge/` `[pending]` | Not started | `AATM-9487748c` ما زالت `ready` |
| مستخدم السكربت ومحوِّلات YAML | `integrations/userscript/` `[pending]` | Not started | الطور 1 من المواصفة |
| مزوّد الوهم للاختبارات | `integrations/mock-provider/` `[pending]` | Not started | شرط لرحلات المتصفح |
| طاولات التنفيذ والعمّال | `workers/execution/` `[pending]` | Not started | — |
| العقد المشتركة (JSON Schema) | `packages/contracts/` `[pending]` | Not started | الواجهة تملك عقدها يدويًا حاليًا |
| غلاف سطح المكتب (Electron) | `apps/desktop/` `[pending]` | Not started | `docs/SPEC.md §4.1` |
| **تكوين الحاويات** (compose + Dockerfiles) | `docker-compose.yml`, `infrastructure/docker/` `[pending]` | Not started | ثلاث مهام `ready`: انظر §3.2 |
| وثائق `docs/SPEC.md §11`/§6 الإلزامية (15 وثيقة) | `docs/ADAPTERS.md` · `docs/ARCHITECTURE_RESEARCH.md` · `docs/DEPENDENCY_AUDIT.md` · `docs/DEPLOYMENT.md` · `docs/DEVELOPMENT.md` · `docs/DEVELOPMENT_LOG.md` · `docs/IMPLEMENTATION_STATUS.md` · `docs/INSTALL.md` · `docs/PROTOCOL.md` · `docs/SOURCE_CODE_REUSE_AUDIT.md` · `docs/SYSTEM_DESIGN.md` · `docs/TECHNICAL_DECISIONS.md` · `docs/UI_GUIDE.md` · `docs/security/REVIEW.md` · `docs/security/SECURITY.md` — **كلها `[pending]`** | Not started | المواصفة تُلزم بها ولا واحد منها موجود؛ لذلك تكون `docs/DELIVERY.md` هذه هي المرجع الحالي للحالة وخطة النشر |

### 3.2 مهام الحاويات في سجل المهام (هي سبب بند §6 في `docs/RUNBOOK.md`)

| معرّف المهمة | العنوان | الحالة |
|---|---|---|
| `AATM-ed0b0d16-e474-4271-93f1-7c3651a0fda1` | Docker stack: compose file, service Dockerfiles, deployment docs, static validation tests | `ready` |
| `AATM-d899439f-9373-4444-9578-ef1c5f58bb9b` | Local runtime environment: compose stack, service images, environment template and deployment guide | `ready` |
| `AATM-dbde89d3-56d3-4e53-8ea4-c7cfa914bc71` | Docker environment and local deployment | `ready` |

**الاستنتاج التسليمي:** «تكوين الحاويات الحالي للمشروع» = **لا شيء**. الوثيقتان مبنيتان على هذا الواقع حرفيًا، ومُحصَّنتان بفحص آلي يمنع ادّعاء `docker compose up` قبل تسليمه (مجموعة «Container-configuration consistency» في `tests/ci/check-delivery-docs.mjs`).

### 3.3 وضعية سجل المهام (الأرقام مأخوذة من `docs/ORCHESTRATION.md` §5.1 ومُتحقَّق منها بالمُدقّق المُسلَّم)

```text
18 مهمة إجمالًا  →  16 ready  ·  1 in_progress  ·  1 done
```

المُتحقَّق منه فعليًا: تحليل المثالَين من الوثيقة وتشغيل `parse_manifest` عليهما (السطر ما قبل الأخير من جدول §7).

---

## 4. خطة النشر (Deployment plan)

### 4.1 مبادئ النشر المطبَّقة الآن

1. **وحدتا النشر:** العملية المباشرة (ما يفعله CI: واجهة بخادم Vite وملفات `npm run build` الثابتة وخلفية uvicorn) **وكومة الحاويات** التي سُلِّمت في `AATM-cd55e4a7` (§10): `docker-compose.yml` بصورتين ومجموعة PostgreSQL 16 مع فحص صحة لكل خدمة. لا تُعرَّف وحدة النشر الثالثة (Electron) بعد.
2. **لا نشر بدون بوابة خضراء** على نفس commit الرأس: `validate` + `typecheck` + `check`؛ و`e2e` تُقبَل خضراء-متخطّية ما دامت الخلفية غير مُسلَّمة.
3. **الأسرار خارج git دائمًا:** `env:VAR_NAME` فقط؛ قيم CI مؤقَّتة صالحة للـ runner فقط.
4. **الدمج بيد المدير** عند اخضرار CI؛ لا force-push ولا تعطيل حماية (`AGENTS.md` §3).

### 4.2 الخطوات المتسلسلة للنشر

| # | الخطوة | الأمر / الإجراء | معيار النجاح | تُنفَّذ اليوم؟ |
|---|---|---|---|---|
| 0 | فحص البيئة وتسجيله | OS + Python + Node + **توفّر Docker** | نتيجة موثَّقة في §7 | ✅ |
| 1 | تثبيت نظيف | `npm ci` ثم `pip install -e ".[test]"` (أو venv) | exit 0 | ✅ |
| 2 | البوابات الثلاث | `bash scripts/check.sh` · `npx tsc --noEmit` · `npm test` | `CHECK PASSED` / صامت / 21 passed | ✅ |
| 3 | فحص تكوين CI والوثائق | `node tests/ci/check-ci-workflow.mjs` + `node tests/ci/check-delivery-docs.mjs` | خضراوان | ✅ |
| 4 | بناء أثر الإنتاج للواجهة | `npm run build` | `frontend/dist` مبنيّ من `frontend` | ✅ |
| 5 | تقديم الملفات الثابتة | خادم ثابتات مع **وكيل `/api` → `:8000`** | `GET /` = 200 و`GET /api/...` يمرّر | ⚠️ يدوي (لا خادم تقديم مُسلَّم) |
| 6 | تشغيل الخلفية | `alembic upgrade head` ثم uvicorn على `127.0.0.1:8000` | `curl $API_BASE_URL/api/health` = 200 | ⛔ **Blocked**: الشريحة غير مُسلَّمة `[pending]` |
| 7 | تحقّق الكومة | `curl` على `/api/agents` عبر منفذ الواجهة (الوكيل + الخلفية سويًا) | 2xx | ⛔ (البند 6 شرط لها) |
| 8 | رحلات E2E | `npx playwright test` | 8 رحلات × مشروعان | ⛔ (البند 6 شرط لها) |
| 9 | النشر عبر الحاويات | `docker compose config --quiet` ثم `docker compose up -d --build` | صحّة الخدمات (حالة `healthy` الثلاث) + `GET /api/health` = 200 | ✅ مُسلَّم (§10) — الإقلاع مُتحقَّق منه في مهمة `containers`؛ ⛔ يبقى تعريض خارجي بلا TLS |
| 10 | إقفال الوثائق | تحديث §6 و§10 من `docs/RUNBOOK.md` و§4 هنا عند كل شريحة جديدة | فحص الوثائق يبقى أخضر | ✅ لهذا الدفع |

### 4.3 النشر عند تسليم الحاويات (نُفِّذ هذا المخطط حرفيًا في §10)

1. خدمة `web`: بناء متعدد المراحل (`npm ci && npm run build` ثم صورة ثابتة تقدّم `frontend/dist`) مع **وكيل `/api`** إلى `backend`.
2. خدمة `backend`: صورة Python 3.12، `pip install -e .`، ثم الترحيلات في `entrypoint` قبل uvicorn، ومجلد بيانات مُسمًّى (named volume) لملف SQLite، فلا يُضمَّن الملف داخل الصورة.
3. خدمة `bridge`: **ربط على `127.0.0.1` فقط**. نشر حاوية جسر مكشوفة على الشبكة يُخالف `docs/SPEC.md §3.2` وترفضه المراجعة.
4. لا Redis ولا RabbitMQ في الوضع الافتراضي (طابور/ناقل داخل العملية). SQLite (WAL) يبقى الوضع المحلي الافتراضي خلف `NEXUS_DATABASE_URL`، وPostgreSQL 16 مُسلَّم كخدمة `db` داخل الكومة للتعددية — `docs/SPEC.md §4.2`؛ Redis خيارًا خلف نفس الواجهات ولم يُهَيَّأ.
5. صحّة الخدمات: فحص صحة يستعلم `/api/health` مع `depends_on: condition: service_healthy`.
6. الأسرار: `env_file` مُستثنى من git + `env:VAR_NAME`؛ لا قيم داخل ملف compose.
7. **بوابة نشر إضافية في CI:** فحص ثابت لملف compose قبل أي إقلاع، ثم إقلاع + فحص صحة بنفس حلقة `wait_http`.
8. التراجع: وسم كل صورة بـ SHA الرأس؛ التراجع = إعادة الإقلاع بالوسم السابق. لأثر الملفات الثابتة: إعادة بناء commit السابق. لا رجوع بالمخطط إلا عبر `alembic downgrade -1` مُوثَّق كما تطلبه `docs/SPEC.md §9`.

### 4.4 خطة ما بعد التسليم (الترتيب الأدنى الذي يفتح المسارات المُعطَّلة)

1. `AATM-e7410b2b` (الخلفية + العقد) → تفتح البنود 6–8 من §4.2.
2. `AATM-0eecd025` و`AATM-6223cccd` (سطح REST للوكلاء والدردشة والجري والموافقات) → تفعّل رحلَتَي الدردشة والجدول الزمني.
3. `AATM-1dbc5f1d` + `AATM-6e8b401c` (هيكل `apps/web` والشاشات + i18n/RTL) → تفعّل رحلة الاتجاهات الثامنة.
4. `AATM-c73bfd0e` (محرّك التنسيق) → يستهلك `orchestrator/manifest.py` المُسلَّم.
5. `AATM-ed0b0d16` + `AATM-d899439f` + `AATM-dbde89d3` (الحاويات) → تفعّل البند 9 من §4.2، ويُلغى تحذير §6 من `docs/RUNBOOK.md`.
6. `AATM-732b98ff` و`AATM-7a3d63bb` و`AATM-e4103400` (i18n/a11y ومطابقة المواصفة) → تُغلِق الفجوات الباقية.

---

## 5. المتطلبات التشغيلية (Operational requirements)

| الفئة | المتطلب | المرجع المُثبَت |
|---|---|---|
| زمن التشغيل | Python ≥3.11 (CI: 3.12) · Node 20 · npm | `requires-python` في `pyproject.toml`، و`setup-node@v4: "20"` |
| المنافذ | `:3000` للواجهة على `0.0.0.0` · `:8000` للخلفية · `API_BASE_URL` يقود الوكيل | `vite.config.ts`, `playwright.config.ts`, CI |
| الشبكات | لا `localhost` في مصدر الواجهة؛ مسارات نسبية `/api` و`/ws` فقط | `AGENTS.md` §6 + `frontend/src/__tests__/no-direct-api-calls.test.ts` |
| البيانات | ملف SQLite بمسار **مُطلق**؛ المخطط من `alembic upgrade head`. في الحاويات: حجم مُسمًّى `postgres-data` لـPostgreSQL | متغيّر CI `NEXUS_DATABASE_URL` + `docker-compose.yml` |
| الحاويات | صور بلا root، منافذ على `127.0.0.1` حصرًا، فحوص صحة، ولا سرّ في ملف حاويات (كلها مفحوصة آليًا) | `infrastructure/docker/*.Dockerfile` + `tests/acceptance/test_container_config.py` |
| الأسرار | `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` — لا تُلتزمان أبدًا | تعليق CI نفسه: «throwaway runner values, not real credentials» |
| الجودة | `scripts/check.sh` (style+types+tests) + `tsc --noEmit` + `npm test` + فحوص `tests/ci/**` | `docs/SPEC.md §9` |
| المراقبة | إشراف الحاويات عبر فحوص الصحة و`restart: unless-stopped`؛ لا إشراف خدمة ذاتي على المضيف ولا مُجمِّع سجلات؛ المراقبة اليوم = سجلات `wait_http`/`docker compose logs` ومجموعات السجل في CI | `docs/SPEC.md §13.3` (هدف) مقابل الواقع |
| قطع الخدمة | kill switch **غير مُسلَّم**؛ الإجراء اليدوي: قتل العملية ثم إعادة الخادم | لا أمر ولا نقطة API مُسلَّمة |
| الأمان | الجسر على `127.0.0.1` حصرًا + تحقّق `Origin` + لا تسجيل لمحتوى الـ prompt — **متطلبات عقد** وتنفيذها `[pending]` | `docs/SPEC.md §3.2` |
| اتّساق الوثائق | فحوص `tests/ci/**` يجب أن تبقى خضراء؛ أي تغيير في `vite.config.ts`/CI/`package.json` **يُلزم** تحديث الوثيقتين في نفس الـ PR | `tests/ci/check-delivery-docs.mjs` |

---

## 6. التوافق مع تكوين الحاويات (Compliance statement)

| الشرط | الحالة |
|---|---|
| الوثائق لا تنسب إلى المستودع ملف حاويات غير موجود | ✅ — كانت `[pending]`؛ صارت مُسلَّمة في §10، والوثائق حُدِّثت في نفس الـ PR (ومن ثم يراقبها `tests/ci/check-delivery-docs.mjs`) |
| خطوات التشغيل لا تعتمد على Docker | ✅ — §3 من `docs/RUNBOOK.md` يعمل بدونه، وبيئة هذا التسليم **لا يتوفر فيها Docker**؛ لذلك نُفِّذ الإقلاع في CI لا محليًا (§7 و§10) |
| القيود الأمنية للحاويات مُعلنة ومُطبَّقة | ✅ — المنافذ منشورة على `127.0.0.1` فقط، بلا حاوية جسر، وبلا root في الصورتين، وبلا سرّ في ملفات الحاويات؛ كلها مفروضة بـ`tests/acceptance/test_container_config.py` |
| خطة النشر لا تخلط بين «حاويات محلية» و«نشر إنتاجي» | ✅ — §4.2 البند 9 ✅ محليًا مع ⛔ للتعريض الخارجي، وبوابة §5 في `docs/DEPLOYMENT.md` ما زالت هي الفاصل |
| فحص آلي يمنع الادّعاء في الاتجاهين | ✅ — مجموعة «Container-configuration consistency» في `tests/ci/check-delivery-docs.mjs`، و36 فحصًا تعاقديًا في `tests/acceptance/test_container_config.py` (منها فحص يُحمِّر البناء إن اختفى `docker-compose.yml` أو ادّعت الوثائق ما لا يوفّره التكوين) |
| لا تناقض مع `docs/SPEC.md` | ✅ — بعد التسليم أصبح `docker compose up` وسيلة متاحة ومُوثَّقة، بينما **الطور 5 (sandbox العزل بحدود CPU/ذاكرة/شبكة) غير مُنفَّذ** ويبقى **blocked** حيث لا Docker على المُضيف ولا يُزيَّف (`docs/SPEC.md §6 Phase 5 DoD`)؛ لا يدّعي أي نص هنا تحقيق DoD الطور 5 |

---

## 7. الفحص النهائي (Final verification — what was actually run)

```bash
node tests/ci/check-delivery-docs.mjs     # فحص تعاقد الوثيقتين + التكوين
bash scripts/check.sh                     # ruff + mypy + pytest
npx tsc --noEmit                          # أنواع TS
npm test                                  # vitest
node tests/ci/check-ci-workflow.mjs       # صحة ملف CI نفسه
```

| الفحص | النتيجة |
|---|---|
| `bash scripts/check.sh` | ✅ `CHECK PASSED` — ruff «All checks passed!»، `3 files already formatted`، mypy «Success: no issues found in 2 source files»، **46 passed** |
| `npx tsc --noEmit` | ✅ exit 0 بلا مخرجات |
| `npm test` | ✅ **21 passed** (5 ملفات اختبار) |
| `node tests/ci/check-ci-workflow.mjs` | ✅ **31 passed, 0 failed** |
| `node tests/ci/check-delivery-docs.mjs` | ✅ **60 passed, 0 failed** — البنية، أوامر npm، وجود المسارات، المنافذ/الصحة/المتغيّرات، وتكوين الحاويات |
| `python3 -m venv .venv` + `pip install -e ".[test]"` | ✅ (بعد تجاوز PEP 668 كما يوثّق §3.1 من الكتاب) |
| تشغيل `parse_manifest` على مثالي سجل المهام | ✅ 18 مهمة (16 ready / 1 in_progress / 1 done) و16 مهمة `ready` |
| `npm run build` | ✅ `✓ 37 modules transformed`؛ المخرجات في `frontend/dist` (index.html + JS 173.51 kB + CSS 1.30 kB) |
| `npx vite preview` | ✅ `200` على `:4173`، يخدم الأثر مع `lang="ar" dir="rtl"` |
| `npm run dev` ثم `curl :3000/` و`curl :3000/api/agents` | ✅ `200` على الجذر؛ ⚠️ `500` + `ECONNREFUSED 127.0.0.1:8000` على مسار الوكيل لأن الخلفية غير مسلَّمة `[pending]` — مطابق تمامًا لسطر الأعطال في §9 من الكتاب |
| `npx playwright test` | ⛔ **لم يُنفَّذ** — لا خلفية `[pending]` ولا متصفحات في البيئة؛ مذكور كفجوة لا كإنجاز |
| أي أمر `docker compose` محليًا | ⛔ **لا يُنفَّذ** — لا Docker في بيئة التسليم؛ نُفِّذ في CI (انظر §10) |
| إعادة تشغيل الفحصين داخل نسخة مُستنسخة حديثًا | ✅ 60 + 31 فحصًا نجحت هناك أيضًا — أي أن البوابة لا تعتمد على `node_modules`/`.venv`/مخرجات بناء محلية، بل على ملفات المتتبَّعة وحدها |
| CI على رأس الـ PR | ✅ **4/4 pass على `4d05a65`** (`validate` · `typecheck` · `check` · `e2e`). للتاريخ: أول تشغيل على `0bb82ef` كان **أحمر** في `validate` لعيب في فحص المسارات نفسه (لا في الوثائق)، وصُلح في `4d05a65` — التفاصيل في §10 من الكتاب وفي الـ commit الثاني |

**جولة المراجعة 1 (2026-11-28):** نصّ المراجعة على قبول المحتوى وخُضرة CI الأربع، وعلى أن العائق الوحيد هو بقاء الطلب مسودة. نُفِّذ المطلوب بلا أي تعديل كودي (`gh pr ready`)، ثم سُجِّلت الواقعة هنا وفي §9 من `docs/RUNBOOK.md` كسطر تعامل مع أعطال، لأن حاجز المسودة يتكرر عند كل عامل يفتح PR مُسوَّدة.

**تسجيل انقطاع للشفافية:** فحص التمهيد المطلوب من AATM توقّع رأس `main` = `e90f2efa618e575698ccb1195f7049da2a60a976`، بينما الرأس الفعلي بعد `git fetch origin main` و`git pull --ff-only` هو `fd2ad42bf4854d6557895413f3e97fee81d123bb`، والـ SHA المتوقَّع **غير موجود** في المستودع إطلاقًا (`git cat-file -t` → unknown object). أُنجِز العمل على الأساس الفعلي `fd2ad42` بتوجيه صريح من صاحب الجلسة، وهذا السطر هو الإشعار المطلوب.

---

## 8. المخاطر والقيود (Risks & limitations)

| # | المخاطرة | الأثر | التخفيف المطبَّق/الموصى به |
|---|---|---|---|
| 1 | الوثائق تصف نظامًا نصف مبنيّ | قراءة خاطئة لجاهزية المنتج | `[pending]` على كل مسار/أمر غير مُسلَّم + فحص آلي (§6) |
| 2 | CI لا يعمل على تغيير الوثائق وحدها قبل هذه الإضافة | بوابة مفقودة | `docs/**` أُضيف إلى `paths` + خطوة فحص في `validate` |
| 3 | تعارض محتمل على `scripts/check.sh` مع PR #6 (بوابة `apps/backend` الشاملة) | تعارض دمج | التوجيه المُثبَّت في رأس الملف: تُبقَى نسخة PR #6 ويُحتفَظ بـ`pytest tests/orchestrator` |
| 4 | انحراف CI لاحقًا عن الوثائق (منفذ/وكيل/متغيّرات) | كتاب تشغيل كاذب | `tests/ci/check-delivery-docs.mjs` يقارن بالملفات المصدرية نفسها |
| 5 | رحلات E2E خضراء ظاهريًا عبر تخطٍّ | اعتماد زائف على الغطاء | موثَّق في §2 البند 12 و§4.2 البند 8؛ يُعاد الفحص عند تسليم الخلفية |
| 6 | لا إشراف خدمة ولا kill switch | عطل يدوي في التشغيل غير المراقَب | §5 هنا و§11 من الكتاب يصرّحان به؛ لا يُعلَن وضع «unattended» |
| 7 | اختلاف SHA التمهيد (§7) | أساس مُراجَع غير متوقَّع | موثَّق؛ على AATM تحديث القيمة أو دفع الـ commit المطلوب |
| 8 | `docs/IMPLEMENTATION_STATUS.md` مطلوب في المواصفة وغير مسلَّم `[pending]` | ازدواج مصدر الحقيقة للحالة | §2 هنا هو المرجع الحالي إلى أن يُسلَّم (`docs/SPEC.md §11`) |

---

## 9. قائمة تحقّق القبول (Acceptance checklist)

| معيار القبول | الحالة | الدليل |
|---|---|---|
| كتاب تشغيل في `docs/RUNBOOK.md` يغطي خطوات التشغيل والتعامل مع الأعطال للنظام المتكامل | ✅ | 12 قسمًا: §2 الاشتراطات، §3–§5 التشغيل، §9 الأعطال (23 بندًا + مصفوفة إعادة تشغيل)، §10 سجل التحقّق |
| وثيقة تسليم في `docs/DELIVERY.md` تسرد القطع المنجزة وخطة النشر | ✅ | §2 (17 بندًا مُدعَّمًا بدليل قابل للتكرار) و§4 (10 خطوات + §4.3 للحاويات + §4.4 للتتابع) |
| توافق الوثائق مع تكوين الحاويات وخط النشر، وبلا تناقض مع `docs/SPEC.md` | ✅ | §6 أعلاه + `tests/ci/check-delivery-docs.mjs` |
| الفحص النهائي للنشر مقابل الوثائق مرّ بنجاح | ✅ | §7: كل البوابات خضراء؛ وما لا يمكن تشغيله مُعلَّم ⛔ بلا تدوير |
| الاختبارات القائمة تمرّ والسلوك الجديد مُغطّى | ✅ | 46 + 21 + 27 + فحوص الوثائق، جميعها أُعيد تشغيلها **بعد** التعديل |
| عنوان الـ PR يبدأ بالمُعرِّف ويستهدف `main` | ✅ | `[AATM-24930b64-b032-4d0c-aefe-0bc279492d99] …` |
| عدم دمج الـ PR يدويًا | ✅ | لم يدمّج العامل الطلب؛ الدمج للمدير عند اخضرار CI (`AGENTS.md` §3) |
| تجاوز عائق المراجعة (الجولة 1): كان الطلب مسودة فتعذّر الدمج بـ`Pull Request is still a draft` | ✅ | حُوِّل إلى جاهز للمراجعة بـ`gh pr ready` على نفس الفرع والرأس `4d05a65` دون أي تعديل كودي لهذا الغرض، وعُطِّم المدير بتعليق على الطلب؛ وسُلِّجت الحالة كسطر عطل في §9 من `docs/RUNBOOK.md` ليُعرف إجراءُه في التسليمات القادمة |


---

## 10. تحديث 2026-11-29 — تسليم تكوين الحاويات (`AATM-cd55e4a7-3b58-46b4-924c-47f5289481ca`)

**النطاق:** عناصر التشغيل الفعلية للحاويات التي كانت تُعطِّل إيقاع `docs/SPEC.md §6` (الطور 5 والطور 7 packaging):
صورتان + compose + فحص صحة لكل خدمة + قالب بيئة + دليل تشغيل، **بلا أي تغيير في كود التطبيق** عدا نقاط ربط لازمة
(الأسطر «مُغيَّر» أدناه).

| # | القطعة | الحالة | الدليل القابل للتكرار |
|---|---|---|---|
| 1 | `docker-compose.yml` (خدمات `db` + `backend` + `frontend`، `depends_on: service_healthy`، أحجام مُسمَّاة، `no-new-privileges:true`) | Complete | `docker compose config --quiet` في مهمة `containers` + 36 فحصًا تعاقديًا في `tests/acceptance/test_container_config.py` |
| 2 | `infrastructure/docker/backend.Dockerfile` (`python:3.12-slim`، `pip install ".[postgres]"`، مستخدم `nexus`، `HEALTHCHECK` على `/api/health`) | Complete | بناء الصورة في CI + `curl -fsS http://127.0.0.1:8000/api/health` |
| 3 | `infrastructure/docker/frontend.Dockerfile` (مرحلتي `build`/`runtime` على `node:20-alpine`: `npm ci` → `npm run build` → تقديم `frontend/dist` بـ`vite preview`) | Complete | بناء الصورة في CI + `curl http://127.0.0.1:3000/` = 200 + `curl http://127.0.0.1:3000/api/health` = 200 عبر الوكيل |
| 4 | `infrastructure/docker/backend-entrypoint.sh` (`alembic upgrade head` ثم `exec uvicorn`، مع `NEXUS_RUN_MIGRATIONS=0`) | Complete | سجل `Running upgrade` من الحاوية في CI + عدّ جداول `public` عبر `psql` + `database: ok` في `/api/health` |
| 5 | `.dockerignore` (يُُبقي `.git`/`.env*`/`*.db*`/`node_modules`/المخرجات خارج سياق البناء) | Complete | فحوص `test_build_context_keeps_the_source_and_drops_state_and_secrets` |
| 6 | `.env.example` + استثناء `.env` في `.gitignore` | Complete | فحوص `test_required_variables_are_documented_in_the_template` و`test_local_env_files_are_ignored_by_git_and_by_docker` |
| 7 | مُغيَّر في `pyproject.toml`: مجموعة `[project.optional-dependencies] postgres = ["asyncpg>=0.29.0"]` | Complete | مشروطة بالحاجة: سائق PostgreSQL للمسار الحاوي، وبقيت SQLite في الاعتماديات الأساسية لبوابة الجودة بلا خادم |
| 8 | مُغيَّر في `vite.config.ts` و`package.json`: كتلة `preview` (نفس منفذ/وكيل `server`) + سكربت `preview` | Complete | `frontend/src/__tests__/vite-preview-proxy.test.ts` (5 فحوص) — بلا كتلة `preview` تفقد الروابط النسبية `/api` و`/ws` عملها خارج خادم التطوير |
| 9 | مُغيَّر في `.github/workflows/ci.yml`: مهمة `containers` + إضافة ملفات الحاويات إلى مُرشِّحَي `paths` | Complete | `node tests/ci/check-ci-workflow.mjs` يبقى أخضر (34 فحصًا) + `test_ci_boots_the_stack_and_waits_for_health` |
| 10 | دليل التشغيل: `docs/DEPLOYMENT.md` §2.5 (وفي §1/§3/§4/§5/§6) و`docs/RUNBOOK.md` §1/§2/§6/§10/§11 | Complete | `node tests/ci/check-required-docs.mjs` + `node tests/ci/check-delivery-docs.mjs` + `tests/test_deployment_config.py` |

**دليل الإقلاع (CI، لا محليًا):** بيئة التسليم لا Docker فيها. مهمة `containers` كانت **حمراء في تشغيلَين** ثم **خضراء**: الأول كشف أن الإقلاع يفشل بعد بناء ناجح للصورتين، والثاني كشف العطل بالحرف — `EACCES: permission denied, open '/src/vite.config.ts.timestamp-….mjs'` لأن `WORKDIR /src` بقي مملوكًا لـroot بينما `vite preview` يكتب config المحوَّل بجانب `vite.config.ts`. صُلح بامتلاك المجلد لـ`node` وأُضيف فحص عقدي يمنعه من العود. الخضراء تُثبت: `docker compose config`، بناء الصورتين، `healthy` لخدمات `db`/`backend`/`frontend`، `GET /api/health` = `status: ok` و`database: ok` مباشرة ومن خلال وكيل الواجهة، `SHOW server_version` = 16.16 مع 23 جدولًا في `public` وسطر `Running upgrade` في سجل الخلفية، وتخطي الترحيل بـ`NEXUS_RUN_MIGRATIONS=0`. هذا هو الفحص الذي يحوّل ادّعاء «الصورة تبدأ وتستجيب لفحص الصحة» إلى دليل.

**ما لم يُسلَّم ولا يُدَّعى:** لا TLS أمام الكومة، لا سجل صور/توقيع، لا نسخة احتياطية مُجرَّبة، لا مراقبة/سجلات
مجمَّعة، لا `alembic downgrade -1` على PostgreSQL (لا يوجد سوى ترحيل واحد، والـ gate يتطلب مرحلَين)، ولا حاوية
للجسر المحلي، ولا بيئة عزل الطور 5. المنافذ منشورة على `127.0.0.1` حصرًا؛ لا تُشغَّل هذه الكومة على شبكة عامّة
قبل إكمال بوابة §5 من `docs/DEPLOYMENT.md`.

**تسجيل انقطاع للشفافية (فحص التمهيد):** توقَّع AATM رأس `main` = `e90f2efa618e575698ccb1195f7049da2a60a976`،
والرأس الفعلي بعد `git fetch origin main` و`git checkout -B main origin/main` و`git pull --ff-only` هو
`558e0c9b8936dcf449dbf2f1ff5fa52fb8a04ba7`، والـ SHA المتوقَّع **غير موجود** في المستودع إطلاقًا
(`git cat-file -t` → unknown object، وGitHub API يعيد 422). أُنجز العمل على الأساس الفعلي `558e0c9`
بتوجيه صريح من صاحب الجلسة بعد التبليغ. هذه هي المرة الثانية التي يتكرر فيها نفس الرقم المتوقَّع في مهام مختلفة
(سجَّلها §7 من هذه الوثيقة على الأساس `fd2ad42`)؛ على AATM تحديث القيمة أو دفع الـ commit المطلوب.
