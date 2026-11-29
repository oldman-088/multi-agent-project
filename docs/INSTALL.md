# دليل التثبيت — NEXUS AGENT OS

> **الحالة:** تعليمات التثبيت والتشغيل المحلي فقط. لا يوجد في المستودع حاليًا Docker Compose أو حزم إنتاج/تثبيت سطح مكتب؛ راجع [`docs/DEPLOYMENT.md`](./DEPLOYMENT.md) قبل أي نشر.
> **المصدر:** الملفات الموجودة في المستودع، وبالأخص `pyproject.toml` و`package.json` و`.github/workflows/ci.yml` و`docs/RUNBOOK.md`.

## 1. المتطلبات

- Git.
- Python 3.11 أو أحدث (CI يثبت Python 3.12).
- Node.js 20 (نسخة CI) وnpm متوافق مع `package-lock.json`.
- `curl` اختياري لفحص الصحة.
- لا يلزم Docker للتشغيل المحلي. Docker وDocker Compose غير مثبتين في بيئة التحقق الحالية، ولا توجد ملفات حاويات في هذا checkout.
- SQLite هو الإعداد الافتراضي. PostgreSQL URL مدعوم في طبقة الاتصال/الترحيلات، لكن لا توجد خدمة PostgreSQL ضمن CI الحالي ولا يُدّعى هنا تحقق التكافؤ معها.

## 2. جلب المصدر وتثبيت الاعتماديات

نفّذ الأوامر من جذر المستودع:

```bash
git clone https://github.com/oldman-088/multi-agent-project.git
cd multi-agent-project
npm ci
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e '.[test]'
```

`npm ci` يثبت ما في `package-lock.json` فقط. الحزمة الإضافية `test` تثبت pytest/pytest-asyncio وruff وmypy وملفات أنواع Python. عند تفعيل PEP 668 استخدم البيئة الافتراضية أعلاه؛ لا تثبّت في Python النظام ولا تستخدم `--break-system-packages`.

## 3. إعداد الإعدادات والأسرار

يقرأ الخادم الإعدادات من متغيرات البيئة عبر `backend/app/core/config.py`. أهمها:

| المتغير | الافتراضي البرمجي | التوجيه |
|---|---|---|
| `NEXUS_DATABASE_URL` | SQLite محلي نسبي `./nexus.db` | في التشغيل المحلي، عيّن مسار SQLite مطلقًا لتفادي اختلاف مجلد العمل؛ مثال صيغة: `sqlite+aiosqlite:////absolute/path/nexus.db`. |
| `NEXUS_JWT_SECRET` | قيمة تطوير مؤقتة | مطلوب تعيين قيمة عشوائية خاصة بكل بيئة قبل التشغيل المشترك أو النشر. لا تضع القيمة في Git أو السجلات. |
| `NEXUS_ENCRYPTION_KEY` | بذرة تطوير مؤقتة | مطلوب مفتاح خاص محفوظ خارج المستودع؛ فقدانه يمنع فك أسرار الاعتماد المحفوظة. |
| `NEXUS_ALLOWED_ORIGINS` | أصول localhost للتطوير و`mock.local` | قائمة مفصولة بفواصل من الأصول الموثوقة فقط؛ لا تستخدم `*` في الإنتاج. |
| `NEXUS_OLLAMA_URL` | `http://127.0.0.1:11434` | اختياري عند استخدام Ollama محليًا. |
| `NEXUS_DEFAULT_AUTONOMY_LEVEL` | `3` | اضبط سياسة ملائمة لمستوى الثقة؛ راجع `docs/SPEC.md §13`. |
| `NEXUS_MIN_USERSCRIPT_VERSION` | `1.0.0` | اختياري، لحد إصدار userscript المقبول. |

لا تضع مفاتيح حقيقية في الملفات أو أوامر محفوظة أو تقارير. يفضل حقنها من مدير أسرار البيئة. `.env` وملفات قواعد البيانات المحلية مستثناة من Git في `.gitignore`، لكن ذلك ليس بديلًا عن إدارة أسرار صحيحة. قيم `NEXUS_*` داخل CI مؤقتة للـ runner وليست بيانات نشر.

مثال تشغيل جلسة تطوير بعد حقن القيم الآمنة في البيئة (لا تكتب القيم في هذا الملف):

```bash
export NEXUS_DATABASE_URL='sqlite+aiosqlite:////absolute/path/nexus-local.db'
# أعد تعيين NEXUS_JWT_SECRET وNEXUS_ENCRYPTION_KEY من مدير أسرار محلي آمن.
```

## 4. تهيئة قاعدة البيانات وتشغيل التطبيق

شغّل ترحيلات Alembic من مجلد `backend/`، ثم شغّل الخادم والواجهة في نافذتين منفصلتين:

```bash
# Terminal 1: من جذر المستودع؛ استخدم مسارًا مطلقًا واحدًا للترحيل والخادم.
export NEXUS_DATABASE_URL='sqlite+aiosqlite:////absolute/path/nexus-local.db'
# أعد تعيين NEXUS_JWT_SECRET وNEXUS_ENCRYPTION_KEY من مدير أسرار محلي آمن.
.venv/bin/alembic -c backend/alembic.ini upgrade head
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000

# Terminal 2: من جذر المستودع
npm run dev
```

إذا شغّلت backend في نافذة أخرى، حمّل فيها نفس `NEXUS_DATABASE_URL` ومفاتيح البيئة؛ لا تجعل Alembic وuvicorn يستخدمان قواعد مختلفة بسبب اختلاف current working directory.

واجهة Vite تستمع على `0.0.0.0:3000` لتناسب معاينة Arena، وتوجّه `/api` و`/ws` إلى `API_BASE_URL` (افتراضيًا `http://127.0.0.1:8000`). لا تضع عنوان backend ثابتًا في كود الواجهة. لتغيير هدف الوكيل محليًا: `API_BASE_URL=http://127.0.0.1:8000 npm run dev`.

> ملاحظة: `backend.app.main` ينفذ تهيئة idempotent للمخطط عند startup إلى جانب الترحيلات. استخدم Alembic كمسار الترقية الموثق؛ لا تعتمد على إنشاء الجداول التلقائي كبديل للترحيلات في نشر مستمر.

## 5. تحقق سريع

```bash
curl --fail http://127.0.0.1:8000/api/health
```

المتوقع استجابة JSON بحالة `ok` بعد اتصال قاعدة البيانات. بعدها افتح `http://127.0.0.1:3000/`. أول استخدام يتيح إعداد حساب المالك. الواجهة والمسارات المتاحة موضحة في [`docs/UI_GUIDE.md`](./UI_GUIDE.md).

## 6. فحوص التثبيت

```bash
bash scripts/check.sh
npx tsc --noEmit
npm test
npm run build
node tests/ci/check-ci-workflow.mjs
node tests/ci/check-delivery-docs.mjs
```

تفاصيل بوابة CI ومسارات E2E في `docs/DEVELOPMENT.md` و`docs/RUNBOOK.md`. لا يتضمن `scripts/check.sh` فحوص TypeScript؛ ينفذ ruff وmypy وpytest وفق محتواه الفعلي.

## 7. حدود معروفة

هذه الخطوات تثبت وتشغّل شرائح الكود الحالية محليًا؛ لا تثبت نموذج Ollama ولا تشغل اختبار Playwright أو userscript داخل متصفح موصول بمزوّد حقيقي. تكامل Browser Bridge الموجود مكتبة/خدمة داخل العملية ونموذج بروتوكول، وليس حزمة جسر مستقلة جاهزة للنشر. لا تستخدم إعدادات التطوير الافتراضية على شبكة عامة. عند اختلاف هذا الدليل مع ملاحظات الحالة القديمة داخل `docs/RUNBOOK.md` أو `docs/DELIVERY.md`، اعتمد مصفوفة الحالة الحالية في `docs/IMPLEMENTATION_STATUS.md` وراجع ملاحظة التحديث أعلى الوثيقتين.
