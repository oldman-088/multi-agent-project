# تدقيق الاعتماديات — NEXUS AGENT OS (`docs/DEPENDENCY_AUDIT.md`)

> يوثق هذا المستند جميع الاعتمادات الخارجية المستخدمة في النظام المُسلَّم في `backend/` و `frontend/` و `orchestrator/` و `integrations/`. يصف ما تم تسليمه فعليًا، ولا يدعي ميزات غير مُسلَّمة. لا توجد أسرار ولا قيم مباشرة حية في هذا المستند. المصادر الوحيدة للحقيقة هي `pyproject.toml` (الخلفية) و `package.json` (الواجهة الأمامية).

## 1. الخلفية (Python) — تبعيات الإنتاج (`pyproject.toml`)

| الحزمة | الإصدار المقيد | الغرض | ملاحظات حول الأسرار |
|---|---|---|---|
| `fastapi` | `>=0.115.0` | إطار واجهة برمجة التطبيقات (FastAPI modular monolith). | لا أسرار في الكود؛ الجلسات موقعة (HMAC-SHA256). |
| `uvicorn[standard]` | `>=0.30.0` | خادم ASGI للواجهة الخلفية. | — |
| `pydantic` | `>=2.7.0` | التحقق من البيانات والنماذج (تُشارَك مع الجسر). | — |
| `sqlalchemy[asyncio]` | `>=2.0.30` | ORM غير متزامن لقاعدة البيانات. | — |
| `aiosqlite` | `>=0.20.0` | محرك SQLite غير متزامن (القاعدة الافتراضية WAL). | — |
| `alembic` | `>=1.13.0` | هجرات قاعدة البيانات (`0001_initial_schema`). | — |
| `argon2-cffi` | `>=23.1.0` | تجزئة رموز مرور المستخدمين (Argon2id). | الرموز لا تُنصح أبدًا. |
| `cryptography` | `>=42.0.0` | التشفير عند الراحة (Fernet) للأسرار. | الأسرار مشفرة، لا تُسجل. |
| `httpx` | `>=0.27.0` | عميل HTTP لاتصال Ollama/OpenAI. | — |
| `pyyaml` | `>=6.0.1` | تحليل أدلة مزودي الخدمة YAML. | — |
| `jsonschema` | `>=4.22.0` | التحقق من مخططات الأدلة والأحداث. | — |

## 2. الخلفية (Python) — تبعيات الاختبار (`pyproject.toml` optional-dependencies `test`)

| الحزمة | الإصدار المقيد | الغرض |
|---|---|---|
| `pytest` | `>=8.0` | إطار الاختبار. |
| `pytest-asyncio` | `>=0.23.0` | دعم الاختبارات غير المتزامنة. |
| `ruff` | `>=0.4` | التنسيق والفحص الثابت (lint). |
| `mypy` | `>=1.8` | فحص الأنواع الثابت. |
| `types-PyYAML` | `>=6.0.12` | أنواع باكنج لـ PyYAML. |
| `types-jsonschema` | `>=4.22.0` | أنواع باكنج لـ jsonschema. |

## 3. الواجهة الأمامية (Node) — تبعيات الإنتاج (`package.json`)

| الحزمة | الإصدار المقيد | الغرض |
|---|---|---|
| `react` | `^18.3.1` | مكتبة واجهة المستخدم (React 18 SPA). |
| `react-dom` | `^18.3.1` | عرض React في المتصفح. |
| `react-router-dom` | `^7.18.7` | التنقل بين الصفحات (تم ترقيته في تدقيق الثغرات — انظر القسم 5). |

## 4. الواجهة الأمامية (Node) — تبعيات التطوير (`package.json` devDependencies)

| الحزمة | الإصدار المقيد | الغرض |
|---|---|---|
| `@playwright/test` | `^1.65.1` | اختبارات النهاية إلى النهاية (E2E). |
| `playwright` | `^1.65.1` | متصفح E2E (يُفتَح في CI ضد المزود التجريبي). |
| `@testing-library/react` | `^16.1.0` | اختبار مكونات React. |
| `@testing-library/jest-dom` | `^6.6.3` | مطابقات DOM للاختبار. |
| `@testing-library/user-event` | `^14.5.2` | محاكاة أحداث المستخدم. |
| `jsdom` | `^25.0.1` | بيئة DOM للاختبار للوحدة. |
| `vitest` | `^5.1.2` | إطار اختبار الواجهة الأمامية (تم ترقيته في تدقيق الثغرات — انظر القسم 5). |
| `vite` | `^8.4.0` | أداة بناء وتطوير الواجهة الأمامية (تم ترقيته في تدقيق الثغرات — انظر القسم 5). |
| `@vitejs/plugin-react` | `^6.3.0` | إضافة React لـ Vite (تم ترقيته ليتوافق مع Vite 8 — انظر القسم 5). |
| `typescript` | `^5.6.3` | لغة الأنواع وفحص الأنواع (`tsc --noEmit`). |
| `@types/node` | `^22.20.7` | أنواع Node.js. |
| `@types/react` | `^18.3.12` | أنواع React. |
| `@types/react-dom` | `^18.3.1` | أنواع React DOM. |

## 5. تدقيق ثغرات npm وإصلاحها — AATM-7b83080a-b78b-4903-bcd8-4b222e37ffb3

### 5.1 الملخص

بتاريخ 2026-11-29، تم إجراء triage لثماني (8) ثغرات npm سبق الإبلاغ عنها في شجرة اعتماديات الواجهة الأمامية. تم تشغيل `npm audit` ضد القفل المُلحَق (`package-lock.json`) قبل التصحيح، فكانت النتيجة **8 ثغرات: 2 حرجة (critical)، 1 عالية (high)، 5 متوسطة (moderate)**. تم إصلاح **جميع الثغرات الثمانية** عبر ترقيات صريحة للاعتماديات (بدون استخدام `npm audit fix --force`)، وتحديث `package.json` و `package-lock.json`، وإعادة التحقق من بوابات الجودة. بعد التصحيح، يُظهر `npm audit` **0 ثغرات**. **لا توجد ثغرات مقبولة** (accepted vulnerabilities) — كل مسار متأثر تم إصلاحه.

### 5.2 الثغرات المُسجلّة قبل التصحيح (`npm audit`، قبل التحديث)

| # | الحزمة المصابة | الشدة | النطاق المتأثر | الإصدار المثبَّت | المسار المتأثر (dependency path) | وسائل الإصلاح المتاحة |
|---|---|---|---|---|---|---|
| 1 | `vitest` | critical | `<=4.1.10` | 2.1.9 | `devDependencies.vitest` ← إطار الاختبار (`npm test`/`vitest run`)؛ يجلب `@vitest/mocker` و `tinypool` و `vite-node` | الترقية إلى `vitest@5.1.2` |
| 2 | `@vitest/mocker` | moderate | `<=4.1.11` | 2.1.9 | تبعية لـ `vitest` — محاكاة redirect mock وتسجيل mocks في إطار الاختبار | تُحل عبر `vitest@5.1.2` (يحتوي `@vitest/mocker@5.1.2`) |
| 3 | `tinypool` | critical | `<=2.1.1` | 1.1.1 | تبعية لـ `vitest` — pool الخوادم العاملة (worker pool) في إطار الاختبار | تُحل عبر `vitest@5.1.2` (أُزيلت `tinypool` من الشجرة تمامًا) |
| 4 | `esbuild` | moderate | `<=0.24.2` | 0.21.5 | تبعية غير مباشرة لـ `vite@5.4.21` — خادم التطوير (dev server) | الترقية إلى `vite@8.4.0` (Vite 8 يستخدم Rolldown/oxc، وتُزيل `esbuild` من الشجرة) |
| 5 | `vite` | high | `<=6.4.3` | 5.4.21 | `devDependencies.vite` ← خادم التطوير وأداة البناء (`vite build`)؛ 8 إشعارات (مسارات .map، launch-editor على Windows، middleware عبر السياقات، `server.fs.allow/deny`) | الترقية إلى `vite@8.4.0` |
| 6 | `vite-node` | moderate | `<=2.2.0-beta.2` | 2.1.9 | تبعية لـ `vitest` — تشغيل الاختبارات عبر Vite | تُحل عبر `vitest@5.1.2` (أُزيلت `vite-node` من الشجرة) |
| 7 | `react-router` | moderate | `6.0.0 - 7.17.0` | 6.30.6 | `dependencies.react-router-dom` ← وقت التشغيل الإنتاجي (التنقل بين الصفحات)؛ إشعاران: إعادة توجيه مفتوحة (CVE-2025-68470) وحقن مكوِّن عبر `deserializeErrors()` في إفراغ SSR | الترقية إلى `react-router-dom@7.18.7` |
| 8 | `react-router-dom` | moderate | `6.0.0-alpha.0 - 7.17.0` | 6.30.6 | `dependencies.react-router-dom` ← واجهة التنقل الإنتاجي (تعتمد على `react-router` المصاب) | الترقية إلى `react-router-dom@7.18.7` |

**تحليل المسار (impact analysis):**
- المجموعة `vitest` / `@vitest/mocker` / `tinypool` / `vite-node` تؤثر على **مسار الاختبار والتطوير فقط** (لا تؤثر على حزمة الإنتاج)، لكنها حرجة بسبب إمكانية تنفيذ تعليمات برمجية عشوائية (RCE) عبر تلوث النموذج الأولي (prototype pollution) عند تشغيل الاختبارات.
- `esbuild` / `vite` تؤثر على **خادم التطوير وأداة البناء**؛ التعرض الرئيسي يصيب المطورين (مثل تجاوز `server.fs.allow`)، ولا يؤثر على الحزمة البنائية النهائية.
- `react-router` / `react-router-dom` تؤثر على **وقت التشغيل الإنتاجي** (مسار التنقل الفعلي في المتصفح) — إشعار إعادة التوجيه المفتوحة وحقن المكون في إفراغ SSR؛ لذلك تمت معالجتها كأولوية.

### 5.3 طريقة الترقيع (بدون `npm audit fix --force`)

تم تنفيذ الترقيات صراحةً لتجنب تغييرات الإصدارات الكبرى المفاجئة التي يفرضها `--force`، ثم التحقق من كل بوابة:

```bash
npm install vitest@^5.1.2 vite@^8.4.0 @vitejs/plugin-react@^6.3.0 react-router-dom@^7.18.7
```

- `vitest@^5.1.2`: يحل الثغرات 1، 2، 3، 6 (يحتوي `@vitest/mocker@5.1.2`، وتُزيل `tinypool` و `vite-node` من الشجرة).
- `vite@^8.4.0`: يحل الثغرتين 4، 5 (Vite 8 يعتمد Rolldown/oxc ويزيل `esbuild` من الشجرة).
- `@vitejs/plugin-react@^6.3.0`: ترقية مُرافِقة ضرورية — الإصدار 4.x القديم يتعارض مع شرط peer لـ Vite 8 (يتطلب plugin-react 6.x).
- `react-router-dom@^7.18.7`: يحل الثغرتين 7، 8. الواجهة الأمامية تستخدم فقط واجهات v6 القياسية (`BrowserRouter`، `Routes`، `Route`، `NavLink`، `useNavigate`، `MemoryRouter`) والتي تبقى مدعومة في React Router 7 (الوضع التصريحي)، و react-router-dom 7 يدعم React 18.
- حدث تعارض في تحليل peer بسبب قفل قديم (`@vitejs/plugin-react@4.7.0` المثبت في القفل السابق)، لذلك تم إعادة توليد `package-lock.json` من تسجيلة محدثة لضمان شجرة متماسكة (resolved tree متسق). تم تحديث `package.json` و `package-lock.json` معًا.

### 5.4 متطلب الإصدار (Node runtime)

`vitest@5.1.2` يشترط `node: ^22.12.0 || ^24.0.0 || >=26.0.0`، و `vite@8.4.0` يشترط `node: ^20.19.0 || >=22.12.0`. ولذلك:

- أُضيف حقل `engines` إلى `package.json` (`"node": "^22.12.0 || >=24.0.0"`) لتوثيق الحد الأدنى الجديد للتشغيل.
- تم تحديث jobs `typecheck` و `e2e` في `.github/workflows/ci.yml` من `node-version: "20"` إلى `node-version: "22"` لأنها تشغل `npm ci` / `npm test` / `npm run build` / Playwright.

### 5.5 النتائج والتحقق

| التحقق | النتيجة |
|---|---|
| `npm audit` (بعد الترقيع) | **found 0 vulnerabilities** (كان 8 سابقًا: 2 critical، 1 high، 5 moderate) |
| `npm test` | **75 اختبارًا ناجحًا** عبر 8 ملفات اختبار (vitest 5.1.2) |
| `npm run typecheck` | ناجح (`tsc --noEmit` بدون أخطاء) |
| `npm run build` | ناجح (vite 8.4.0، 34 وحدة محولة) |
| `bash scripts/check.sh` | **CHECK PASSED** (ruff check + ruff format + mypy strict + pytest: 223 اختبار، 1 skipped) |

### 5.6 الثغرات المقبولة (Accepted vulnerabilities)

**لا توجد ثغرات مقبولة.** تم إصلاح الثغرات الثمانية جميعها، ولم يتم ترك أي مسار متأثر دون معالجة.

### 5.7 الأعمال المتبقية (Outstanding work)

- لا توجد أعمال متبقية مطلوبة لإصلاح الثغرات الثمانية — الشجرة نظيفة حسب `npm audit`.
- توصيات متابعة (خارج نطاق هذه المهمة): تشغيل `npm audit` كجزء من CI لمنع عودة الثغرات، ومراقبة تحديثات الإصدارات الرئيسية المستقبلية لـ Vite/Vitest/React Router.

## 5أ. الاعتماديات الخاصة بفحص تكافؤ PostgreSQL — `AATM-bdc75989`

### 5أ.1 الاعتماديات المستخدمة

| الحزمة | المجموعة | الغرض في هذا الفحص | ملاحظات |
|---|---|---|---|
| `asyncpg` | `[project.optional-dependencies] postgres` (`pyproject.toml`) | سائق PostgreSQL غير المتزامن الذي يستخدمه SQLAlchemy و`backend/alembic/env.py` (بعد `normalize_async_database_url`) | **ليس** اعتمادًا أساسيًّا: تُثبَّته مهمة `check` في CI بـ `pip install -e ".[test,postgres]"`، وتُثبَّته مهمة `containers` داخل الصورة |
| `pytest` / `pytest-asyncio` | `[test]` | تشغيل `tests/test_postgres_parity.py` داخل بوابة `scripts/check.sh` | موجودة سابقًا |
| `alembic` | تبعية أساسية | تشغيل دورة `upgrade head → downgrade base → upgrade head` على الخادم | موجودة سابقًا |
| `sqlalchemy[asyncio]` | تبعية أساسية | انعكاس المخطط (reflection) والمقارنة مع `Base.metadata` | موجودة سابقًا |

لا تُضيف هذه المهمة أي اعتمادية إنتاج جديدة: `asyncpg` كان تعتمدية اختيارية مُعلنة سابقًا، وهذه أول بوابة CI تُثبّتها وتستخدمها.

### 5أ.2 ما يفحصه وكيف

`tests/test_postgres_parity.py` يقرأ `NEXUS_TEST_POSTGRES_URL` (مثال: `postgresql://user:password@127.0.0.1:5432/postgres`). عند غيابه **يُتخطّى كل فحص PostgreSQL بسبب صريح مُسجَّل** (`NEXUS_TEST_POSTGRES_URL is not set ... recorded skip, not a pass`) — ولا يُنتج نتيجة مزيفة. ويُتخطّى كذلك عند غياب سائق `asyncpg`، أو عند تعيين المتغيّر إلى خادم غير قابل للوصول (`no PostgreSQL server is usable ... recorded skip, not a pass`) كي لا تُقرأ بيئة بلا خادم كفشل تكافؤ. عند توفّر خادم قابل للوصول:

1. يُنشئ قاعدة بيانات عابرة باسم عشوائي `nexus_parity_<hex>` على نفس الخادم (لا يلمس مخطط/بيانات قاعدة الـ URL نفسها) ويُسقطها في النهاية، مع `DROP DATABASE ... WITH (FORCE)` على PostgreSQL 13+ وحذف آمن عند مقاطعة التشغيل.
2. ينفّذ `alembic upgrade head` ثم `downgrade base` ثم `upgrade head` على PostgreSQL (عبر `NEXUS_DATABASE_URL` كما في `backend/alembic/env.py`) و`upgrade head` على قاعدة SQLite مؤقتة (`tempfile`).
3. يقارن: تطابق الجداول/الأعمدة (النوع، عدم السماحية) والمفاتيح الأساسية مع `Base.metadata`، والجداول/الأعمدة/الفهارس/قيود UNIQUE/المفاتيح الأجنبية (`ON DELETE`) بين SQLite وPostgreSQL، ويُثبّت بالاسم الفرق الوحيد المسموح: فهارس PostgreSQL الضمنية لقيود UNIQUE غير المفهرسة صريحًا (`organizations_slug_key`، `browser_devices_credential_hash_key`، …).
4. ينفّذ دورة ORM صغيرة: `server_default` (`autonomy_level=3`، `display_name=Owner`، `role=owner`)، عمود `sa.JSON`، انتهاك UNIQUE، و`ON DELETE CASCADE`.

### 5أ.3 النتائج الفعلية (2026-11-30)

| التحقق | النتيجة |
|---|---|
| الخادم | PostgreSQL **16.2** (خادم محلي عابر في جلسة التسليم؛ ليس خادم إنتاج) |
| `alembic upgrade head` على PostgreSQL | ✅ نجح (`Running upgrade -> 0001_initial_schema`) وأنشأ 22 جدول تطبيق + `alembic_version` |
| `alembic downgrade base` على PostgreSQL | ✅ نجح وأسقط **كل** جداول التطبيق وأبقى `alembic_version` |
| `alembic upgrade head` ثانيًا | ✅ نجح |
| مطابقة المخطط لِـ `Base.metadata` | ✅ 22/22 جدولًا؛ 0 فروق في النوع/عدم السماحية/المفاتيح الأساسية/الفهارس/قيود UNIQUE/المفاتيح الأجنبية |
| تكافؤ SQLite ↔ PostgreSQL | ✅ 0 فروق في الجداول/الأعمدة/المفاتيح الأساسية/الفهارس غير الفريدة/قيود UNIQUE/المفاتيح الأجنبية و`ON DELETE` |
| فرق DDL الوحيد المسموح | فهارس PostgreSQL الضمنية: `organizations_slug_key`، `users_email_key`، `auth_sessions_token_hash_key`، `browser_devices_credential_hash_key`، `uq_org_member_org_user`، `uq_adapter_org_provider_ver`، `uq_agent_version_num`، `uq_events_run_sequence`، `uq_tool_def_org_slug` (تُنشئ SQLite قيدًا لا فهرسًا) |
| دورة ORM على PostgreSQL | ✅ `server_default` و`sa.JSON` وUNIQUE و`ON DELETE CASCADE` |
| `pytest tests/test_postgres_parity.py` بلا `NEXUS_TEST_POSTGRES_URL` | ✅ `7 passed, 8 skipped` — السبعة الثابتة (وجود الهجرة، صراحة التخطي، رفض URL غير PostgreSQL، خادم غير قابل للوصول، سلامة اعتماد قاعدة العزل، ربط البوابة، مطابقة الوثائق) تمر، والثمانية التي تحتاج خادمًا تُتخطّى بسببه المُسجَّل (لا نتيجة مزيفة) |
| `pytest tests/test_postgres_parity.py` مع `NEXUS_TEST_POSTGRES_URL` | ✅ `15 passed` (0 skipped) — على خادم socket محلي، وعلى خادم TCP بكلمة مرور مطابق لخدمة CI |

### 5أ.4 ما لا يثبته هذا الفحص (حدود صريحة)

- لا يثبت نشرًا إنتاجيًّا على PostgreSQL: لا نسخ احتياطي/استعادة مُجرَّبان، ولا TLS، ولا ترقية نسخة الخادم، ولا حجم بيانات حقيقي.
- **علة اكتُشفت وأُصلحت في هذه المهمة:** كانت قاعدة العزل تُبنى بـ `str(URL)`، وSQLAlchemy يُخفي كلمة المرور كـ `***`، فتصل كلمة مرور غير صحيحة إلى Alembic ويفشل `upgrade head` على أي خادم يتطلب كلمة مرور (خدمة CI تحديدًا). لم يظهر ذلك محليًا لأن الخادم المحلي بلا كلمة مرور. الإصلاح: `render_as_string(hide_password=False)`، مع اختبار انحدار ثابت (`test_the_scratch_url_keeps_the_password_the_server_accepts`).
- لا يثبت ترقية قاعدة بيانات **تحتوي بيانات** من إصدار سابق (الهجرة الوحيدة الحالية `0001_initial_schema` تُنشئ المخطط من الصفر).
- لا يغطي أي هجرة مستقبلية تلقائيًا: أي `versions/0002_*.py` جديدة يجب أن تمر بنفس الدورة، والفحص يقرأ سلسلة Alembic كاملة لذلك يغطيها عند إضافتها.
- لا يقارن أنواع PostgreSQL الدقيقة بالأطوال (مثل `VARCHAR(64)`) بين اللهجتين؛ يقارن عائلة النوع، بينما يتحقق فحص المطابقة مع ORM من النوع الكامل على PostgreSQL.

## 6. الاعتمادات غير المباشرة (Transitive)

الاعتمادات غير المباشرة تُدار بواسطة بيئة بايثون الافتراضية (`.venv`) و `pip` للخلفية، وبمدير حزم Node للواجهة الأمامية. لا تُدرج تفصيلياً هنا؛ تُثبّت تبعاً لـ `pyproject.toml` و `package.json` وتُقفل الإصدارات في بيئة النشر. بعد تدقيق الثغرات، تم إغلاق الإصدارات في `package-lock.json` المُعاد توليده على النسخ المصححة (`vitest@5.1.2`، `vite@8.4.0`، `react-router-dom@7.18.7`، `@vitejs/plugin-react@6.3.0`).

## 7. أمن الأسرار والمُعرفات

- لا تُخزّن أسرار ولا مفاتيح API ولا رموز ولا كلمات مرور ولا كوكيز في المستودع أو السجلات.
- تعتمد الاتصالات التي تحتاج مفتاح API (مثلاً `OpenAICompatibleConnection`) على مرجع بيئة `env:VAR_NAME` (`validate_credential_ref` في `backend/app/core/security.py`) وتُحل من `os.environ` دون تسجيل القيمة.
- اتصال API مغلق افتراضيًا ولا يُفعّل إلا بمرجع بيئة صالح.

## 8. تدقيق التراخيص

يُفحص ترخيص كل اعتماد قبل الإضافة (SPEC §3.4). الاعتمادات أعلاه مرخصة بشكل متساهل (MIT/BSD/Apache) بشكل شائع، ولكن يجب التحقق من ملف LICENSE لكل حزمة عند النشر. لا يُنسخ كود مصدري من أي اعتماد؛ تُستخدم جميعها كحزم (راجع `docs/SOURCE_CODE_REUSE_AUDIT.md`).

لا توجد أسرار ولا قيم مباشرة حية في هذا المستند.
