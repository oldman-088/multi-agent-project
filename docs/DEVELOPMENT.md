# دليل التطوير — NEXUS AGENT OS

> المرجع المعماري الأعلى هو `docs/SPEC.md`. هذه الوثيقة تصف الشجرة الحالية، لا كل أهداف المواصفة. اقرأ [`docs/IMPLEMENTATION_STATUS.md`](./IMPLEMENTATION_STATUS.md) قبل اعتماد أي قدرة على أنها منجزة، و[`docs/SECURITY_REVIEW.md`](./security/REVIEW.md) قبل تغيير حدود الثقة.

## 1. خريطة الشيفرة

| الجزء | موقعه | مسؤوليته الحالية |
|---|---|---|
| واجهة React/Vite/TypeScript | `frontend/src/` | لوحة القيادة، إعداد المالك/الدخول، الدردشة، الوكلاء، الاتصالات، التشغيلات، الموافقات، تفضيلات اللغة والمظهر. |
| عميل الشبكة | `frontend/src/api/client.ts` | نقطة اتصال الواجهة الوحيدة؛ المسارات `/api` و`/ws` نسبية وتمر عبر وكيل Vite. |
| FastAPI | `backend/app/` | REST للمصادقة والوكلاء والاتصالات والتشغيلات والموافقات والتدقيق والسياسات؛ `/api/health` وWebSocket للأحداث. |
| النماذج والترحيلات | `backend/app/models/`, `backend/alembic/` | SQLAlchemy async وSQLite WAL افتراضيًا؛ ملف الترحيل في `backend/alembic/versions/`. |
| موصلات النماذج | `backend/app/connections/` | واجهة موحدة وموصلات محلية / API متوافقة / جلسة متصفح، مع إعلان القدرات. |
| runtime وTool Gateway | `backend/app/runtimes/`, `backend/app/tools/` | حلقة ReAct وأدوات مقيدة بالسياسة والتدقيق. |
| جسر المتصفح وuserscript | `integrations/browser_bridge/`, `integrations/userscript/` | بروتوكول، حالة/اقتران، طابور لكل علامة مع إعادة سحب، adapters، وهيكل userscript. المشغّل المستقل: `python -m integrations.browser_bridge.src.app` (على `127.0.0.1:8765`)، وفحوصه: `tests/test_browser_bridge_app.py` ورحلة `tests/e2e/spec_bridge_ws_journey.spec.ts`. |
| سجل التنسيق | `orchestrator/` | تحليل/تحقق سجل المهام وفق العقد الوحيد `docs/ORCHESTRATION.md`. |
| CI والاختبارات | `.github/workflows/`, `tests/` | بوابات Python وTypeScript وunit/acceptance وE2E وفحوص الوثائق. |

## 2. البيئة وسير التطوير

المتطلبات المعيارية هي Python 3.11+، Node 20، npm. التثبيت والخطوات الآمنة لإعداد الأسرار في `docs/INSTALL.md`. لا تلتزم `.env` أو قاعدة بيانات أو ملفات جلسات/متصفح. لا تعمل على فرع مشترك؛ حافظ على فرع Arena المخصص للمهمة، ولا تغيّر الفرع.

أوامر التطوير من جذر المشروع:

```bash
# بوابة Python الموصى بها
bash scripts/check.sh
# أو أجزاء منها: style | types | tests
bash scripts/check.sh style
bash scripts/check.sh types
bash scripts/check.sh tests

# بوابة الواجهة
npx tsc --noEmit
npm test
npm run build

# بوابة المستخدم النص (SPEC §6 Phase 1.3)
npm run build:userscript    # يبني integrations/userscript/dist/nexus.user.js من src/
npm run typecheck:userscript
npm run test:userscript     # jsdom: adapters، streaming، typed errors، reconnect، runtime E2E

# فحوص workflow والوثائق (Node built-ins)
node tests/ci/check-ci-workflow.mjs
node tests/ci/check-delivery-docs.mjs
node tests/ci/check-required-docs.mjs
```

`npm run dev` يشغّل Vite على المنفذ 3000. للـ API شغّل Alembic ثم `uvicorn backend.app.main:app --host 127.0.0.1 --port 8000`. إعداد الوكيل في `vite.config.ts`؛ واجهة المتصفح لا تستدعي `localhost` مباشرة. المسار المباشر بلا Docker يبقى إدارتين منفصلتين (Vite وuvicorn)، أما كومة الحاويات فتشغَّل بأمر واحد وبلا إعداد يدوي عبر `scripts/docker-up.sh` (يولّد `.env` بقيم عشوائية ثم ينفّذ `docker compose up --build`).

## 3. بوابة الجودة المنشورة

`.github/workflows/ci.yml` يفعّل CI على Pull Requests وعلى تغييرات `docs/**` والملفات المحددة، ويحتوي:

1. `validate`: مدقق workflow، مدقق RUNBOOK/DELIVERY، مدقق الوثائق الإلزامية، مدقق تقرير التقدّم، ومدقق جرد لقطات RTL/LTR (`tests/ci/check-a11y-snapshots.mjs` — بلا متصفح).
2. `typecheck`: `npm ci` ثم `npx tsc --noEmit` و`npm test` و`npm run build` إذا كان `tsconfig.json` موجودًا، ثم `npm run build:userscript` و`npm run typecheck:userscript` و`npm run test:userscript` إذا كان `integrations/userscript/src/build.mjs` موجودًا.
3. `check`: تثبيت `.[test]` ثم `bash scripts/check.sh` إذا كان السكربت موجودًا. السكربت نفسه يشغّل ruff lint/format وmypy وpytest (`tests/orchestrator`, `tests/acceptance`, `tests/test_spec_conformance.py`, `tests/test_browser_bridge_app.py`)، ثم يبني حزمة المستخدم النص ويشغّل عقد الجسر↔النص `tests/test_userscript_bundle.py` (يتخطّى البناء إن لم يوجد `node`).
4. `e2e`: يكتشف الشرائح، يثبت الاعتماديات، يرحّل قاعدة البيانات، يبدأ uvicorn وVite، ينتظر `/api/health` وواجهة الويب، ثم يشغّل Playwright. المهمة تستخدم `127.0.0.1:8000`/`:3000` وقيم أسرار مؤقتة خاصة بالـ runner؛ لا تنسخها إلى أي بيئة.
5. `run_qa_checks`: بوابة الدمج الخاصة بشرائح التنسيق (`python -m backend.app.orchestrator --scope orchestrator`).
6. `a11y`: بوابة الوصولية وRTL/LTR: `npm ci`، ثم جرد اللقطات (`check-a11y-snapshots.mjs`)، ثم `npx playwright install --with-deps chromium`، ثم `npm run test:a11y` على Vite محلي مع ردود API مُثبَّتة داخل الحزمة (لا حاجة إلى الخلفية)، ثم رفع `test-results/` و`playwright-report/` كأثر `a11y-rtl-screenshots`. لا تُعيد هذه المهمة كتابة أي لقطة ملتزمة.
7. `containers`: بناء وتهيئة كومة `docker compose` وفحوص صحتها؛ المهمة الوحيدة التي تلمس Docker.

### 3.1 لقطات RTL/LTR — كيف تُلتقط وتُحدَّث

- مصدر الحقيقة الوحيد للقطات: `tests/a11y/support/snapshots.ts` (كل صفحة في `ar` و`en` + `fa` لشاشتين، بمقاس `1280×800`). أي صفحة جديدة في `MAIN_PAGES` تحتاج لقطتي `ar-rtl` و`en-ltr` وإلا فشلت مهمة `validate`.
- لتحديث لقطة بعد تغيير تصميم مقصود: `npm run screenshots` (`UPDATE_SCREENSHOTS=1`) ثم مراجعة الفرق في الـ PR. لا يكتب CI اللقطة الملتزمة أبدًا.
- لجرد اللقطات محليًا بلا متصفح: `node tests/ci/check-a11y-snapshots.mjs`.

وجود job `e2e` في YAML لا يعني أن كل رحلة نجحت على كل commit: تقرير GitHub Checks على رأس الفرع هو المصدر للحالة الفعلية. كذلك وجود مهمة `a11y` لا يعني أن axe مرّ على رأس معيّن؛ راجع أثر `a11y-rtl-screenshots` للرأس نفسه. `scripts/check.sh` لا يشغّل Playwright أو اختبار frontend؛ لهذه أوامر مستقلة أعلاه. لا يفرض المسار الحالي ESLint أو ترحيلات PostgreSQL؛ حزمة المستخدم النص تُبنى وتُختبر في `typecheck` وفي `scripts/check.sh`.

## 4. قواعد التغيير

- اتبع `docs/SPEC.md` و`docs/API.md` لعقد REST، و`docs/ORCHESTRATION.md` بوصفه عقد سجل المهام الوحيد.
- أضف/حدّث اختبارًا مع كل سلوك كودي. اختبارات FastAPI/الخدمات تضاف إلى مجموعات pytest الملائمة؛ واختبارات React إلى `frontend/src/**/*.test.{ts,tsx}`؛ وفحوص وثائق/CI البسيطة تستخدم Node built-ins تحت `tests/ci/`.
- واجهة الشبكة تستخدم `apiClient` فقط. استخدم المسارات النسبية `/api/...` و`/ws/...` ولا تضف `localhost` أو `127.0.0.1` إلى `frontend/src/`.
- استخدم خصائص CSS المنطقية (`margin-inline-*`, `padding-inline-*`, `inset-inline-*`, `text-align: start/end`) بدل اتجاهات يسار/يمين لثبات RTL/LTR. راجع `docs/UI_GUIDE.md`.
- افحص تغييرات Python عبر ruff وmypy وpytest؛ لا تتجاوز فشل الاختبار أو تخفيه. لا تدّع تحقق PostgreSQL أو E2E أو مزود فعلي دون تشغيله وتسجيل الدليل.
- المحتوى القادم من المستخدم أو الوكيل أو صفحة متصفح غير موثوق؛ مرّره عبر تحقق/تنقية/سياسة مناسبة. كل قرار أداة يخضع إلى Tool Gateway والتدقيق.
- لا تسمح للجسر بربط شبكي عام. لا تقرأ cookies أو قواعد بيانات المتصفح ولا تتجاوز CAPTCHA أو login/verification wall.

## 5. فحوص التطوير المحلية

الترتيب العملي بعد تعديل:

```bash
bash scripts/check.sh
npx tsc --noEmit
npm test
npm run build
node tests/ci/check-ci-workflow.mjs
node tests/ci/check-delivery-docs.mjs
node tests/ci/check-required-docs.mjs
```

إذا كانت التغييرات لا تخص إحدى الشرائح، سجّل سبب عدم تشغيل فحوصها في سجل التطوير، ولا تصفها بأنها ناجحة. `npx playwright test` يتطلب تشغيل الواجهة والخلفية ومتصفح Playwright؛ راجع `docs/RUNBOOK.md` وإعداد `playwright.config.ts`، ولا تشغله باعتباره دليلًا على backend من دون stack قائم.

## 6. وثائق متابعة الشيفرة

حدّث `docs/IMPLEMENTATION_STATUS.md` عند تغير الحالة، و`docs/DEVELOPMENT_LOG.md` في نهاية كل جلسة: البيئة، العمل، القرارات، الاعتماديات، الأوامر والنتائج، المخاطر والخطوة التالية. وثائق الأمان: `docs/security/SECURITY.md` و`docs/security/REVIEW.md`. دليل استخدام الواجهة: `docs/UI_GUIDE.md`.

## 7. ملاحظة عن وثائق التسليم السابقة

تحتوي نسختا `docs/RUNBOOK.md` و`docs/DELIVERY.md` على جداول حالة ونتائج تحقق مؤرخة/منقولة من snapshot أقدم، وبعضها يقول إن backend غير موجود رغم وجود `backend/app/main.py` في الشجرة الحالية. أضيفت ملاحظة أعلى هاتين الوثيقتين تحيل إلى أدلة الحالة الحالية. لا تنقل أرقامًا/نتائج CI قديمة إلى تقرير جديد؛ افحص الملفات والاختبارات في الفرع الحالي.