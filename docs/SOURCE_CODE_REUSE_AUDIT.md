# تدقيق إعادة استخدام الكود المصدري — NEXUS AGENT OS (`docs/SOURCE_CODE_REUSE_AUDIT.md`)

> يوثق هذا المستند كل كود مصدري أُعيد استخدامه من مشاريع خارجية في النظام المُسلَّم في `backend/` و `frontend/` و `orchestrator/` و `integrations/`، وفقاً لـ `docs/SPEC.md` §3.4 (الترخيص). يصف كلwadعاء ما تم تنفيذه واختباره فقط؛ لا يُدَّعى أي ميزة غير مُسلَّمة. لاcrets ولا قيم مباشرة حية في هذا المستند.

## 1. المنهجية

وفقاً لـ SPEC §3.4:
- يُفضَّل استخدام المشاريع كما ** تبعيات حزم (package dependencies)** على نسخ كودها المصدري.
- يُنسخ الكود فقط عند الضرورة، فقط من مصادر مرخصة بشكل متساهل ومتوافقة مع هذا المشروع، مع الاحتفاظ بإشعارات حقوق النشر.
- يُفحص الترخيص لكل دليل؛ بعض المستودعات تحتوي أدلة تحت تراخيص مختلفة.
- إذا لم يكن هناك ملف ترخيص، لا يُنسخ.
 يُسجَّل كل ملف منسوخ في الجدول أدناه.

## 2. النتيجة: لا كود خارجي منسوخ

**لم يُنسخ أي كود مصدري من أي من المشاريع المرجعية الـ 12 الواردة في `docs/SPEC.md` Appendix A** (OpenHands، DeerFlow، AgentScope، AutoGen Studio، ChatDev، AATM، CrewAI، CAMEL، Agno، MetaGPT، LangGraph، OpenManus). أبحاث واجهة المستخدم تلك كانت مدخلات تصميمية فقط؛ لم يُؤخذ منها أي كود مصدري إلى هذا المستودع.

كل الكود المصدري في `backend/` و `frontend/` و `orchestrator/` و `integrations/` أصلي ومكتوب لهذا المشروع. جميع الاعتمادات الخارجية تُستخدم كحزم مثبتة (راجع `docs/DEPENDENCY_AUDIT.md`)، وليس كنسخ من الكود المصدري.

## 3. جدول الملفات المنسوخة

| المشروع | المكون | الملف الأصلي | الترخيص | طريقة إعادة الاستخدام | التعديلات |
|---|---|---|---|---|---|
| — | — | — | — | — | — |

الجدول فارغ لأن لا ملفاً قد نُسخ من مشاريع خارجية.

## 4. المشاريع المرجعية (مدخلات تصميم فقط)

المشاريع التالية أُبحثت كمدخلات تصميم (SPEC Appendix A) ولم يُنسخ منها كود:

OpenHands، DeerFlow، AgentScope، AutoGen Studio، ChatDev، AATM، CrewAI، CAMEL، Agno، MetaGPT، LangGraph، OpenManus.

## 5. الاعتمادات كحزم

تُستخدم الاعتمادات التالية كحزم مثبتة (ليست كنسخ من الكود المصدري)، وتُدرج تفصيلياً في `docs/DEPENDENCY_AUDIT.md`:

الخلفية (Python، `pyproject.toml`): `fastapi`، `uvicorn[standard]`، `pydantic`، `sqlalchemy[asyncio]`، `aiosqlite`، `alembic`، `argon2-cffi`، `cryptography`، `httpx`، `pyyaml`، `jsonschema` (وتبعيات الاختبار: `pytest`، `pytest-asyncio`، `ruff`، `mypy`، `types-PyYAML`، `types-jsonschema`).

الواجهة الأمامية (Node، `package.json`): `react`، `react-dom`، `react-router-dom` (وتبعيات التطوير: `@playwright/test`، `@testing-library/*`، `@types/*`، `@vitejs/plugin-react`، `jsdom`، `playwright`، `typescript`، `vite`، `vitest`).

## 6. إشعارات الحقوق

بما أن لا كوداً مُنسوخاً، لا توجد إشعارات حقوق خارجية مرفقة في هذا المستودع. إذا أُضيف كود منسوخ في مرحلة مستقبلية، يجب:
1. التحقق من ملف الترخيص والتوافق مع الترخيص الخاص بالمشروع.
2. الاحتفاظ بإشعار حقوق النشر الأصلي.
3. إضافة صف إلى الجدول في القسم 3 أعلاه.

لاcrets ولا قيم مباشرة حية في هذا المستند.
