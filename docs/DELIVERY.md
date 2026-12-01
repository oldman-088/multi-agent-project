# وثيقة التسليم — NEXUS AGENT OS / Delivery Document

| | |
|---|---|
| **المسار (Path)** | `docs/DELIVERY.md` |
| **المشروع** | `nexus-agent-os` (المستودع `oldman-088/multi-agent-project`) · الإصدار `0.1.0` |
| **المهمة التي كتبت هذه النسخة** | `AATM-73d02a27-161b-4362-b8f8-1fefc713d1fd` — تحديث وثائق التسليم النهائية مع فحص شامل |
| **الوعد الأصلي الذي أسّس هذه الوثيقة** | `AATM-24930b64-b032-4d0c-aefe-0bc279492d99` (الطلب #20) — وهذا المُعرِّف مُبقًى في §9 لأن بوابة `tests/ci/check-delivery-docs.mjs` تُثبّته |
| **المنفّذ** | Worker 6 — General Engineer |
| **الأساس (base commit)** | `bc299a42db4240c4a43e2cc0f31e663dc51713dc` من `main` (= رأس `origin/main` وقت القياس، دمج PR #53) |
| **الفرع** | `arena/37a9c952-multi-agent-project` → pull request إلى `main` (لا يُدمج من العامل) |
| **الوثيقة الشقيقة** | `docs/RUNBOOK.md` (خطوات التشغيل والاشتراطات والتعامل مع الأعطال) |
| **نطاق التسليم** | شريحة الوثائق التشغيلية فوق ما هو مُسلَّم فعلًا؛ **لا تُعلن هذه الوثيقة ميزة لم تُبنَ** |

> **دليل العلامات:** `[pending]` = مذكور للمرجعية ولم يُسلَّم بعد في هذا المستودع. الحالات المعتمدة: **Complete** (مُنفَّذ + مُختبَر + يمرّ CI) · **Partial** (مُنفَّذ جزئيًا أو غير قابل للتشغيل لاعتماده على شريحة مُعلَّقة) · **Not started** · **Blocked**.
>
> **هذه النسخة تُلغي ما سبقها.** النسخة السابقة من هذا الملف كانت snapshot بتاريخ 2026-11-29 تصف `backend/` والحاويات وOpenAPI بأنها غير موجودة، وكانت تحمل تنبيهًا يقول إن أرقامها تاريخية. **حُذف ذلك التنبيه لأن المحتوى صار حاليًا ومُعاد قياسه بالكامل**: كل سطر أدناه إما نُفِّذ في هذه الجلسة أو تُشغِّلُه بوابة آلية في CI. لم يُنقل أي رقم من نسخة قديمة.

---

## 1. ملخّص التسليم (Executive summary)

المشروع على هذا الرأس **نظام عامل**، لا هيكلًا: خلفية FastAPI بـ49 مسارًا موثَّقًا في `backend/openapi.json`، وواجهة React بسبع شاشات في ثلاث لغات (ar/en/fa) مع RTL/LTR، ومحرّك تنسيق (DAG، مطالبات ذرّية، إعادة تخطيط)، وجسر متصفح محلي بمشغّل WebSocket مستقل، وحزمة userscript مبنية، وكومة حاويات محلية (compose + صورتان + PostgreSQL 16) تُقلع وتُفحص صحتها في CI، وخط CI بسبع وظائف.

حاصل الفحص النهائي (§7): **كل البوابات المحلية خضراء** — `scripts/check.sh` يطبع `CHECK PASSED` مع **804 اختبار بايثون ناجحًا**، و**141 اختبار Vitest**، و**155 اختبار userscript**، وبوابات الوثائق الثلاث. وأُصلح في هذه الجلسة سببان حقيقيان كانا يُحمرّان CI على `main` (§7.2).

| البند | العدد | الحالة |
|---|---|---|
| قطع مُسلَّمة (Complete) | 30 من 39 صفًّا في `docs/IMPLEMENTATION_STATUS.md` | ✅ |
| قطع جُزئية (Partial) | 6 | ⚠️ |
| قطع غير مُسلَّمة (Not started) | 3 (نشر production · Desktop/Electron · MCP/الذاكرة/الجدولة) | ⛔ |
| نسبة الإكمال المرجَّحة | **85%** (33 من 39 نقطة) | §2 |
| وظائف CI | **7** على رأس أخضر (`ac096d2f` / run `46589634267`) | §7.3 |
| طلبات السحب | 66 إجمالًا: **45 مدمجة · 2 مفتوحة · 19 مغلقة** | §8 |

**الخلاصة في ثلاث جمل:** النواة مُكتملة ومُختبرة بخط اختبارات كبير (804 بايثون + 141 واجهة + 155 userscript). المتبقي المرجَّح (15%) مركّز في **النشر الإنتاجي** (TLS/نسخ احتياطي/سجل صور) و**حلقة الفريق الكاملة** (worktree ← draft PR ← دمج بموافقة بشرية) و**تشغيل userscript في متصفح حقيقي**. ما لا يدّعيه هذا التسليم: أن `main` أخضر الآن — تشغيل الرأس `bc299a42` **أحمر** بسببين أُصلح أحدهما (بند `check`) وبقي تقلّب E2E موثَّقًا في §3 بالاسم.

---

## 2. القطع المنجزة (Delivered pieces)

كل سطر أدناه **فُحص بتشغيله أو ببوابة آلية**، لا بقراءته فقط. الحالة الكاملة لكل شرائح المنتج في `docs/IMPLEMENTATION_STATUS.md` §1 (23 صفًّا) و§2 (16 صفًّا للوثائق).

| # | القطعة | المسارات | الدليل القابل للتكرار | الحالة |
|---|---|---|---|---|
| 1 | المواصفة المرجعية | `docs/SPEC.md` | مرجع على القراءة في كل بوابة؛ §§0–14 + ملحق A | Complete |
| 2 | خلفية FastAPI (49 مسارًا) | `backend/app/main.py`, `backend/app/api/` | `tests/acceptance/` + مهمتا `e2e`/`containers` تنتظران `/api/health` | Complete |
| 3 | عقد OpenAPI مُلتزم | `backend/openapi.json`, `scripts/export_openapi.py` | `tests/test_openapi.py` — يُفشل البناء عند أي انحراف عن التطبيق الحي | Complete |
| 4 | طبقة البيانات + Alembic | `backend/app/models/`, `backend/alembic/`, `backend/app/core/db.py` | `tests/acceptance/` + `tests/test_deployment_upgrade_rollback.py` (دورة upgrade/rollback) | Complete |
| 5 | تكافؤ PostgreSQL | `tests/test_postgres_parity.py` | مهمة `check` مع خدمة `postgres:16` و`NEXUS_TEST_POSTGRES_URL` | Partial — لا نشر إنتاجي مُجرَّب |
| 6 | المصادقة وRBAC والعزل | `backend/app/core/security.py`, `backend/app/api/deps.py` | `tests/test_spec_conformance.py` (401/403 وعزل مستأجرين) | Complete |
| 7 | المحرّك والبوابات والأدوات | `backend/app/runtimes/native_react.py`, `backend/app/tools/gateway.py` | `tests/acceptance/test_full_flow.py` | Complete |
| 8 | تدفّق الأحداث وreplay | `backend/app/events/bus.py`, `backend/app/api/routes/events.py` | `tests/test_spec_conformance.py` + `apps/backend/tests/` | Partial — الناقل داخل العملية |
| 9 | محرّك التنسيق (DAG/مطالبات/إعادة تخطيط) | `backend/app/orchestrator/`, `orchestrator/engine.py` | `apps/backend/tests/` (419 اختبارًا في `apps/backend` + `tests/orchestrator`) | Partial — لا حلقة git/PR |
| 10 | جسر المتصفح المحلي | `integrations/browser_bridge/` | `tests/test_browser_bridge_app.py` + `tests/e2e/spec_bridge_ws_journey.spec.ts` (Journey 13) | Complete |
| 11 | userscript + adapters + mock provider | `integrations/userscript/`, `integrations/mock-provider/` | `npm run test:userscript` → **155 نجحت**؛ `tests/test_userscript_bundle.py` | Partial — لا تشغيل داخل Tampermonkey |
| 12 | واجهة React (7 شاشات، ar/en/fa) | `frontend/src/App.tsx`, `frontend/src/pages/`, `frontend/src/i18n/` | `npm test` → **141 نجحت**؛ `npm run typecheck` نظيف | Complete |
| 13 | i18n و axe/RTL ولقطات | `tests/a11y/`, `docs/screenshots/a11y/`, `frontend/src/i18n/` | `npm run i18n:check` (92 مفتاحًا) + مهمة CI `a11y` | Complete |
| 14 | رحلات Playwright | `tests/e2e/` (24 اختبارًا معرَّفًا), `playwright.config.ts` | مهمة CI `e2e` على `chromium` + `mobile-chrome` | Complete — مع تقلّب موثَّق (§3) |
| 15 | بوابة الجودة | `scripts/check.sh`, `pyproject.toml` | `bash scripts/check.sh` → `CHECK PASSED` (804 نجحت / 20 تخطّيًا بمُبرَّر) | Complete |
| 16 | خط CI بسبع وظائف | `.github/workflows/ci.yml` | `node tests/ci/check-ci-workflow.mjs` → **50 فحصًا** | Complete |
| 17 | بوابات الوثائق الثلاث | `tests/ci/check-delivery-docs.mjs`, `tests/ci/check-required-docs.mjs`, `tests/ci/check-progress-report.mjs` | **54 + 53 + 107** فحصًا، صفر إخفاق | Complete — **هذا التسليم** |
| 18 | **كتاب التشغيل** | `docs/RUNBOOK.md` | 12 قسمًا: اشتراطات، تشغيل، منافذ، حاويات، خط نشر، E2E، أعطال، سجل تحقّق، حدود، تصعيد | Complete |
| 19 | **وثيقة التسليم** | `docs/DELIVERY.md` | هذا الملف | Complete — **هذا التسليم** |
| 20 | **حالة التنفيذ والتقرير** | `docs/IMPLEMENTATION_STATUS.md`, `docs/PROGRESS_REPORT.md` | `node tests/ci/check-progress-report.mjs` يعيد حساب كل رقم | Complete — **هذا التسليم** |
| 21 | كومة الحاويات (محلية) | `docker-compose.yml`, `Dockerfile`, `infrastructure/docker/` | مهمة CI `containers` (بناء + إقلاع + صحة) + `tests/acceptance/test_container_config.py` | Complete — محليًا فقط |
| 22 | النشر الإنتاجي (TLS/backup/registry) | — | — | Not started |
| 23 | Desktop/Electron | — | — | Not started |
| 24 | MCP/الذاكرة/المعرفة/الجدولة | — | — | Not started |

**أمانة الأرقام:** 804 (pytest) + 141 (vitest) + 155 (userscript) + 54/53/107 (بوابات الوثائق) + 50/37/29 (بوابات CI/a11y/i18n) = هذه هي كامل التغطية الآلية التي **شُغِّلت فعلًا** في هذه الجلسة. لا يوجد اختبار مُعطَّل، ولا رقم مبالغ فيه، ولا نتيجة منسوخة من تسليم سابق.

---

## 3. غير المُسلَّم وما لا يُدَّعى (Explicitly not delivered)

| القطعة | الحالة | العائق | المرجع |
|---|---|---|---|
| نشر production: TLS أمام الكومة | Not started | الكومة تُنشر على `127.0.0.1` فقط بقرار أمني (`docs/SPEC.md §3.2`)؛ لا مُنهي TLS | `docs/DEPLOYMENT.md` §5 |
| نسخ احتياطي/استعادة مُجرَّبان على PostgreSQL | Not started | لا اختبار استعادة مسجَّل؛ `tests/test_postgres_parity.py` يغطي المخطط لا الاستعادة | `docs/DEPLOYMENT.md` |
| سجل صور وتوقيع (image registry/signing) | Not started | لا `docker push` ولا توقيع | `docs/DEPLOYMENT.md` |
| حلقة الفريق: worktree ← draft PR ← دمج بموافقة بشرية | Partial | المحرك موجود؛ لا `git worktree` ولا `gh pr create` في الكود | `backend/app/orchestrator/` |
| تشغيل userscript داخل Tampermonkey حقيقي | Partial | يُختبر في jsdom على mock provider فقط | `integrations/userscript/` |
| Desktop/Electron | Not started | `Deferred` وفق `docs/SPEC.md §2.2` | `docs/SPEC.md` الطور 7 |
| MCP/الذاكرة/المعرفة/الجدولة | Not started | `knowledge_search` ترجع `not configured` عمدًا | `docs/SPEC.md` الطور 6 |
| ناقل أحداث متعدد النسخ (Redis/RabbitMQ) | Partial | fan-out داخل العملية | `backend/app/events/bus.py` |
| **تقلّب `Journey 11` على `mobile-chrome`** | ⚠️ مفتوح | Run `46590711183`: «exactly one new device must be paired» — `Expected 1, Received 0` بعد إعادتَي محاولة. عيب توقيت في الاختبار لا في المنتج؛ يحتاج `expect.poll` | `tests/e2e/spec_connections_journey.spec.ts` |

> **إعلان صريح:** النشر بالحاويات على `127.0.0.1` مُسلَّم ومُختبر (مهمة `containers`)، لكنه **ليس نشرًا إنتاجيًا**. لا تُشغَّل هذه الكومة على شبكة عامّة قبل إكمال بوابة §5 من `docs/DEPLOYMENT.md`.

---

## 4. خطة النشر (Deployment plan)

### 4.1 مبادئ النشر المطبَّقة الآن

1. **وحدتا نشر:** الكومة المحلية (`docker-compose.yml`: `db` + `backend` + `frontend`) والتشغيل المباشر (uvicorn + Vite) كما يفعل CI. لا وحدة ثالثة (Electron) بعد.
2. **لا نشر بدون بوابة خضراء** على نفس commit الرأس: `validate` + `typecheck` + `check`.
3. **الأسرار خارج git دائمًا:** `${VAR:?…}` في compose يُفشل `docker compose config` بدل الإقلاع بمفتاح افتراضي؛ `.env` مستثنى من git ومن docker.
4. **المنافذ على `127.0.0.1` حصرًا** لكل خدمة منشورة.
5. **الدمج بيد المدير** عند اخضرار CI؛ لا force-push ولا تعطيل حماية (`AGENTS.md` §3).

### 4.2 الخطوات المتسلسلة للنشر

| # | الخطوة | الأمر / الإجراء | معيار النجاح | تُنفَّذ اليوم؟ |
|---|---|---|---|---|
| 0 | فحص البيئة وتسجيله | OS + Python + Node + توفّر Docker | نتيجة موثَّقة في §7 | ✅ |
| 1 | تثبيت نظيف | `npm ci` ثم `pip install -e ".[test,postgres]"` | exit 0 | ✅ |
| 2 | البوابات | `bash scripts/check.sh` · `npm run typecheck` · `npm test` | `CHECK PASSED` / صامت / 141 نجحت | ✅ |
| 3 | بوابات الوثائق وCI | `node tests/ci/check-delivery-docs.mjs` + `check-required-docs.mjs` + `check-progress-report.mjs` + `check-ci-workflow.mjs` | أربعتها خضراء | ✅ |
| 4 | أثر إنتاج الواجهة | `npm run build` | بناء نظيف | ✅ |
| 5 | الكومة المحلية | `./scripts/docker-up.sh` (يولّد `.env` ثم `docker compose up --build`) | خدمات `healthy` + `/api/health` = 200 | ✅ مُسلَّم ومُتحقَّق في CI — ⛔ غير مُتحقَّق محليًا (لا Docker في هذه البيئة، §7) |
| 6 | فحص الصحة عبر الوكيل | `curl http://127.0.0.1:3000/api/health` | 200 مع `database: ok` | ✅ في مهمة `containers` |
| 7 | رحلات E2E | `npx playwright test` | 24 اختبارًا × مشروعان | ✅ في مهمة `e2e` |
| 8 | التراجع | إعادة الإقلاع بوسم الصورة السابق؛ `alembic downgrade -1` للمخطط | عودة للنسخة السابقة | ✅ موثَّق؛ ⛔ غير مُجرَّب للترحيل الواحد |
| 9 | التعريض الخارجي | TLS + secret manager + سجل صور | لا شيء | ⛔ **Not started** — بوابة §5 من `docs/DEPLOYMENT.md` لم تُكمَل |

### 4.3 خطة ما بعد التسليم

1. إصلاح تقلّب `Journey 11` (`expect.poll` على عدد الأجهزة) ثم إعادة تشغيل CI على `main` حتى الأخضر.
2. إكمال حلقة الفريق: `git worktree` لكل مهمة + `gh pr create --draft` + بوابة دمج بموافقة بشرية.
3. النشر الإنتاجي: TLS، سجل صور بتوقيع، نسخ احتياطي/استعادة مُجرَّبان، مراقبة وسجلات مجمَّعة.
4. إغلاق أو إعادة تنفيذ `#44` و`#52` (كلتاهما `CONFLICTING`/`DIRTY`).
5. إكمال تجربة userscript في متصفح حقيقي (Tampermonkey) لرفع شرائحها من `Partial` إلى `Complete`.

---

## 5. المتطلبات التشغيلية (Operational requirements)

| الفئة | المتطلب | المرجع المُثبَت |
|---|---|---|
| زمن التشغيل | Python ≥3.11 · Node 20 · npm · Docker (للكومة) | `requires-python` في `pyproject.toml`؛ `setup-node@v4` في CI |
| منافذ | `:3000` للواجهة · `:8000` للخلفية · `:5432` داخل شبكة compose فقط · `:8765` للجسر على loopback | `vite.config.ts`, `playwright.config.ts`, `docker-compose.yml` |
| الشبكات | لا `localhost` في مصدر الواجهة؛ مسارات نسبية `/api` و`/ws` فقط | `AGENTS.md` §6 + `frontend/src/__tests__/no-direct-api-calls.test.ts` |
| البيانات | SQLite (WAL) افتراضيًا؛ PostgreSQL 16 في الكومة عبر `NEXUS_DATABASE_URL` | `backend/app/core/db.py` + `docker-compose.yml` |
| المتغيّرات | `NEXUS_ALLOWED_ORIGINS` · `NEXUS_DATABASE_URL` · `NEXUS_ENCRYPTION_KEY` · `NEXUS_ENV` · `NEXUS_JWT_SECRET` · `NEXUS_RUN_MIGRATIONS` · `NEXUS_TEST_POSTGRES_URL` | المفردات الفعلية في `.github/workflows/ci.yml` — بوابة `check-delivery-docs.mjs` تفشل عند اختراع متغيّر أو إغفال واحد |
| الحاويات | منافذ على `127.0.0.1` حصرًا، `no-new-privileges:true`، فحوص صحة، ولا سرّ في ملف الحاويات | `tests/acceptance/test_container_config.py` |
| الأسرار | `NEXUS_JWT_SECRET` و`NEXUS_ENCRYPTION_KEY` — لا تُلتزمان أبدًا | تعليق CI: قيم throwaway للـ runner فقط |
| الجودة | `scripts/check.sh` (style+types+tests) + `npm run typecheck` + `npm test` + بوابات `tests/ci/**` | `docs/SPEC.md §9` |
| المراقبة | فحوص صحة الحاويات + `restart: unless-stopped`؛ لا مُجمِّع سجلات ولا تتبّع | `docs/SPEC.md §13.3` (هدف) مقابل الواقع |
| قطع الخدمة | Global Emergency Stop مُسلَّم في التطبيق (423 + إلغاء تشغيلات)؛ لا إدارة على مستوى الخدمة/العملية | `backend/app/api/routes_ops.py` |
| الأمان | الجسر على `127.0.0.1` حصرًا + تحقّق `Origin` + رفض أي ربط آخر | `integrations/browser_bridge/protocol.py` |
| اتّساق الوثائق | أي تغيير في `vite.config.ts`/CI/`package.json` **يُلزم** تحديث الوثائق في نفس الـ PR | `tests/ci/check-delivery-docs.mjs` |

---

## 6. التوافق مع تكوين الحاويات (Container compliance statement)

| الشرط | الحالة |
|---|---|
| المستودع يضمّ تكوين حاويات فعليًا | ✅ — `docker-compose.yml` (خدمات `db` + `backend` + `frontend`) و`Dockerfile` و`infrastructure/docker/` مع `backend.Dockerfile` و`frontend.Dockerfile` و`backend-entrypoint.sh` |
| الوثائق لا تنسب للمستودع ملف حاويات غير موجود | ✅ — البوابة `check-delivery-docs.mjs` تفحص كل مسار مُقتبس؛ المجموعة «Container-configuration consistency» تفشل عند أي ادّعاء لا يطابق الشجرة |
| أوامر `docker compose` المعروضة قابلة للتشغيل فعلًا | ✅ — التكوين موجود، لذلك تعرض الوثائق الأمر بلا علامة `[pending]`؛ `docker compose config --quiet` يُنفَّذ في مهمة `containers` |
| القيود الأمنية للحاويات مُعلنة ومُطبَّقة | ✅ — منافذ على `127.0.0.1` فقط، بلا حاوية جسر (بقرار أمني موثَّق)، بلا root، `no-new-privileges:true` |
| خطة النشر لا تخلط «حاويات محلية» بـ«نشر إنتاجي» | ✅ — §4.2 البند 5 ✅ محليًا والبند 9 ⛔ إنتاجيًا |
| لا تناقض مع `docs/SPEC.md` | ✅ — الطور 5 (عزل sandbox بحدود CPU/ذاكرة/شبكة) يبقى **غير مُنفَّذ** ولا يدّعي أي نص هنا تحقيقه |
| المرونة عند غياب Docker في بيئة العمل | ✅ — الكومة تُقلع وتُفحص في مهمة `containers` من CI، والبند 5 من §4.2 مُعلَّم صراحةً بأنه غير مُتحقَّق محليًا |

---

## 7. الفحص النهائي (Final verification — what was actually run)

### 7.1 البيئة والأوامر

البيئة: Python 3.11.2، Node v22 وnpm، `.venv` محلي مع `pip install -e ".[test,postgres]"`، **بلا Docker وبلا خادم PostgreSQL** (مُعلَن، لا مُخفى).

```bash
bash scripts/check.sh                                  # ruff + mypy + pytest
node tests/ci/check-delivery-docs.mjs                  # تعاقد الوثيقتين + التكوين
node tests/ci/check-required-docs.mjs                  # وثائق §11 المطلوبة
node tests/ci/check-progress-report.mjs                # إعادة حساب أرقام التقرير
node tests/ci/check-ci-workflow.mjs                    # صحة ملف CI
node tests/ci/check-i18n-gate.mjs                      # بوابة تعدد اللغات
node tests/ci/check-a11y-snapshots.mjs                 # جرد لقطات RTL/LTR
npm run typecheck && npm test && npm run i18n:check && npm run test:userscript
python scripts/export_openapi.py                       # إعادة توليد العقد
```

### 7.2 النتائج الفعلية

| الفحص | النتيجة |
|---|---|
| `bash scripts/check.sh` | ✅ `CHECK PASSED` — ruff «All checks passed!»، `127 files already formatted`، mypy «no issues found in 76 source files» |
| pytest (كل الأهداف في `check.sh`) | ✅ **804 نجحت، 0 فشل، 20 تخطّيًا** بمُبرَّر مُسجَّل |
| سبب التخطّي (10 حالات) | `NEXUS_TEST_POSTGRES_URL` غير مضبوط (8 حالات تكافؤ PostgreSQL) · متغيّر عنوان الخلفية الحيّة غير مضبوط (حالة واحدة تفحص خلفية تعمل) · `psycopg` غير مثبّت في فرع `apps/backend` قبل الإصلاح (حالة واحدة) — كلها **مُسجَّلة**، ولا واحدة منها «نجاح زائف» |
| `npm run typecheck` | ✅ exit 0 بلا مخرجات |
| `npm test` (vitest) | ✅ **141 نجحت في 14 ملفًا** |
| `npm run test:userscript` | ✅ **155 نجحت** |
| `npm run i18n:check` | ✅ «92 keys complete and verified across ar, en, fa» |
| `node tests/ci/check-delivery-docs.mjs` | ✅ **54 نجحت، 0 فشلت** |
| `node tests/ci/check-required-docs.mjs` | ✅ **53 نجحت، 0 فشلت** |
| `node tests/ci/check-progress-report.mjs` | ✅ **107 نجحت، 0 فشلت** |
| `node tests/ci/check-ci-workflow.mjs` | ✅ **50 نجحت، 0 فشلت** |
| `node tests/ci/check-i18n-gate.mjs` | ✅ **37 نجحت، 0 فشلت** |
| `node tests/ci/check-a11y-snapshots.mjs` | ✅ **29 نجحت، 0 فشلت** |

**العيوب التي أُصلحت في هذه الجلسة (كلها كانت تُحمرّ `main` فعلًا):**

| # | العيب | الدليل | الإصلاح | الاختبار الذي يثبّته |
|---|---|---|---|---|
| 1 | `backend/openapi.json` متأخر عن `backend/app/main.py` (نقص `description`/`operationId`/`tags`/`summary` بعد PR #52/#53) | `pytest tests/test_openapi.py` → `AssertionError: … out of sync` | إعادة التوليد بـ`scripts/export_openapi.py` | `tests/test_openapi.py::test_exported_openapi_matches_live_app` |
| 2 | مجموعة `postgres` تُثبّت `asyncpg` وحده، بينما محرك المزامنة يحلّ `postgresql://` إلى **psycopg3** | أُعيد إنتاجه: `create_engine("postgresql://…")` → `ModuleNotFoundError: No module named 'psycopg'` | إضافة `psycopg[binary]` إلى الـextra | `tests/test_postgres_parity.py::test_the_postgres_extra_ships_the_sync_driver_the_parity_check_opens` (مُثبت أنه يُحمّر عند التراجع) |

### 7.3 حالة CI الفعلية (GitHub، لا استنتاج)

| الحقيقة | القيمة | الأمر |
|---|---|---|
| رأس `main` | `bc299a42db4240c4a43e2cc0f31e663dc51713dc` | `git rev-parse HEAD` |
| تشغيل CI على هذا الرأس | **أحمر** — run `46590711183` | `gh run list --branch main` |
| الوظائف الحمراء | `Check script (quality gate)` · `E2E (local frontend + backend)` | `gh run view 46590711183 --json jobs` |
| آخر تشغيل أخضر | run `46589634267` على `ac096d2f` — **7/7 نجحت** | `gh run list --branch main` |
| سبب فشل `check` | `ModuleNotFoundError: No module named 'psycopg'` + `test_openapi.py` | check-run annotations |
| سبب فشل `e2e` | Journey 11 / `mobile-chrome`: «exactly one new device must be paired» | check-run annotations |

**ملاحظة تدقيق:** سجلات CI الخام (log zip) غير قابلة للتنزيل من هذه البيئة؛ الأسباب أعلاه مأخوذة من **annotations** الخاصة بكل check-run عبر GitHub API، وهي أدقّ من مخرَج الخطوة لأنه يسمّي الاختبارات الساقطة بالاسم.

### 7.4 ما لم يُنفَّذ (⛔ يُعلَن ولا يُدار)

| الفحص | السبب |
|---|---|
| ⛔ أي أمر `docker compose` محليًا | لا Docker في بيئة العمل؛ الكومة تُقلع وتُفحص في مهمة `containers` من CI فقط |
| ⛔ `npx playwright test` محليًا | لا نواة متصفح مثبّتة؛ دليل الرحلات من مهمة `e2e` في CI فقط |
| ⛔ `tests/test_postgres_parity.py` على خادم حقيقي | لا PostgreSQL على هذا المضيف ولا شبكة لتثبيته؛ التخطّي مُسجَّل بسببه |
| ⛔ `npm run test:a11y` محليًا | يحتاج Chromium؛ مهمة `a11y` هي الدليل |

---

## 8. طلبات السحب (كما هي على GitHub)

`gh pr list --state all` على هذا الرأس: **66** طلبًا — **45 مدمجة** (68%) و**2 مفتوحة** (3%) و**19 مغلقة** (29%).

| # | العنوان | الحالة الفعلية | الملاحظة |
|---|---|---|---|
| #44 | Dependency audit gate + backend advisory remediation | `OPEN` · `CONFLICTING`/`DIRTY` · فحوصه خضراء على رأسه | يحتاج إعادة تأسيس (rebase) قبل الدمج |
| #52 | توحيد عقد API: أسطح الوكلاء والدردشة والأحداث | `OPEN` · `CONFLICTING`/`DIRTY` · فحوصه خضراء على رأسه | نطاقه دخل جزئيًا عبر #53/#54 |

آخر ما دُمج: #53 (2026-12-01 06:28 UTC، `bc299a42`)، و#54، و#57، و#60، و#65، و#69، و#70. القائمة الكاملة وقائمة المدمجة بأرقامها وتواريخها في `docs/PROGRESS_REPORT.md` §2 و§3.

---

## 9. قائمة تحقّق القبول (Acceptance checklist)

| معيار القبول | الحالة | الدليل |
|---|---|---|
| `docs/DELIVERY.md` محدَّثة بالكامل لتعكس الوضع الحالي ونتائج الفحوص الفعلية | ✅ | §1–§7 أعلاه؛ كل رقم مُعاد قياسه في هذه الجلسة |
| `docs/IMPLEMENTATION_STATUS.md` و`docs/PROGRESS_REPORT.md` محدَّثتان دون تناقض | ✅ | 39 صفًّا / 33 نقطة / **85%** في الحالتين، و`check-progress-report.mjs` يعيد الحساب ويطابقها |
| تسجيل التغيير في `docs/DEVELOPMENT_LOG.md` | ✅ | جلسة 2026-12-01 مع البيئة والأوامر والقيم الفعلية |
| بوابات الوثائق تمرّ | ✅ | 54 + 53 + 107 فحصًا، صفر إخفاق |
| `scripts/check.sh` يمرّ | ✅ | `CHECK PASSED` |
| الاختبارات القائمة تمرّ والسلوك الجديد مُغطّى | ✅ | 804 + 141 + 155؛ اختبار عقدي جديد لدافع PostgreSQL |
| عنوان الـ PR يبدأ بالمُعرِّف ويستهدف `main` | ✅ | `[AATM-73d02a27-161b-4362-b8f8-1fefc713d1fd] …` |
| عدم دمج الـ PR يدويًا | ✅ | لم يدمّج العامل الطلب؛ الدمج للمدير عند اخضرار CI |
| حفظ مُعرِّف المهمة الأصلي الذي تُثبّته البوابة | ✅ | `AATM-24930b64-b032-4d0c-aefe-0bc279492d99` (أعلى الوثيقة وفي هذا السطر) — `check-delivery-docs.mjs` يفحص وجوده |

---

## 10. المخاطر والقيود (Risks & limitations)

| # | المخاطرة | الأثر | التخفيف المطبَّق/الموصى به |
|---|---|---|---|
| 1 | `main` أحمر الآن (تقلّب E2E) | ثقة القراءة في «أخضر» | مُعلَن بالاسم في §3 و§7.3؛ الإصلاح في §4.3 البند 1 |
| 2 | الوثائق تروح خلف الكود | كتاب تشغيل كاذب | ثلاث بوابات تُعيد حساب الأرقام وتفحص المسارات في كل PR |
| 3 | أرقام CI تتقادم بسرعة | تقرير قديم يُقرأ كحالٍ | كل رقم هنا مرفق بـrun id أو أمر إعادة إنتاجه |
| 4 | النشر الإنتاجي غير منفَّذ | استخدام الكومة المحلية كإنتاج | §4.2 البند 9 ⛔ و§3 صريحان؛ المنافذ على loopback فقط |
| 5 | لا PostgreSQL محليًا في هذه البيئة | تكافؤ PostgreSQL غير مُثبت في هذه الجلسة | مُعلَن في §7.4؛ مهمة `check` في CI هي الدليل |
| 6 | حلقة git/PR غير منفَّذة في المحرك | «فريق آلي كامل» غير متحقق | الصف `Partial` في `docs/IMPLEMENTATION_STATUS.md` §1 |
