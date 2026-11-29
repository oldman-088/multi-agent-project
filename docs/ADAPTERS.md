# أدلة مزودي الخدمة — NEXUS AGENT OS (`docs/ADAPTERS.md`)

> يوثق هذا المستند كيفية كتابة واختبار دليل مزود خدمة (provider adapter) بصيغة YAML التصريحية المستخدم في جسر المتصفح المحلي. يصف كلwadعاء ما تم تنفيذه واختباره فقط؛ لا يُدَّعى أي ميزة غير مُسلَّمة. المرجع: `docs/SPEC.md` (§6 Phase 1.3، §3.3). التنفيذ في `integrations/browser_bridge/adapters.py` (`ADAPTER_JSON_SCHEMA`، `AdapterRegistry`، `validate_adapter_yaml`). العقود المرتبطة: `docs/PROTOCOL.md` و `docs/API.md`.

## 1. المفهوم

الدليل هو ملف YAML تصريحي يصف واجهة مزود ذكاء اصطناعي (عناصر الإدخال، الإرسال، الإيقاف، حاوية الرد، مؤشر التوليد، منتقيات التوقف، قواعد الإكمال، والقدرات). يُجلب الدليل النشط من الجسر أثناء التشغيل، لذا تعديل مزود أعيد تصميمه يعني تعديل YAML فقط بدون إعادة بناء المستخدم النص. الأنواع المسلّمة افتراضيًا: `mock` و `generic`.

## 2. هيكل المخطط (Schema)

الجذر هو كائن يحتوي على الحقول التالية فقط (`additionalProperties: False`):

| الحقل | النوع | مطلوب | الوصف |
|---|---|---|---|
| `provider` | string | نعم | معرف المزود (مثلًا `mock`، `generic`). |
| `origins` | array of string | لا | أصول للدليل (تُستخدَم للتحقق من المنشأ). |
| `selectors` | object | نعم | منتقيات CSS لواجهة المزود (انظر القسم 2.1). |
| `stop_selectors` | array of string | نعم (غير فارغ) | منتقيات شاشات التوقف (تحقق، تسجيل دخول، جدار شروط). |
| `completion` | object | نعم | قواعد اكتشاف اكتمال الرد (انظر القسم 2.2). |
| `capabilities` | object | نعم | قدرات صادقة الصادقة (انظر القسم 2.3). |

### 2.1 حقل `selectors`

| المنتقي | مطلوب | الوصف |
|---|---|---|
| `input` | نعم | حencil إدخال المطالبة. |
| `send` | نعم | زر الإرسال. |
| `stop` | نعم | زر الإيقاف. |
| `reply_container` | نعم | حاوية عرض الرد. |
| `generating_indicator` | نعم | مؤشر "يولد الآن". |
| `keep_working_button` | لا | زر "الاستمرار". |
| `pr_button` | لا | زر "إنشاء PR". |
| `repository_selector` | لا | منتقي اختيار المستودع. |

### 2.2 حقل `completion`

| الحقل | النوع | الشرط | الوصف |
|---|---|---|---|
| `stable_ms` | integer | بحد أدنى 50 | مدة ثبات نص الرد قبل اعتباره مكتملًا. |
| `timeout_ms` | integer | بحد أدنى 500 | مهلة الإكمال القصوى. |

### 2.3 حقل `capabilities`

| الحقل | القيم المسموح بها | الوصف |
|---|---|---|
| `streaming` | `supported` \| `partial` \| `unsupported` \| `not_verified` | دعم التوليد المتدفق. |
| `agent_mode` | `supported` \| `partial` \| `unsupported` \| `not_verified` | دعم وضع الوكيل (الأوامر). |
| `usage_reporting` | `unsupported` فقط | تقارير الاستخدام (جلسات المتصفح تُبلغ `null`). |

كل قدرة تُبلغ بواحدة من القيم الأربع فقط (SPEC §3.3 — لا تُبتكر قدرات).

## 3. الدليلان المسلّمان افتراضيًا

يُسجل الجسر عند بدء التشغيل دليلين:

### `mock` (المزود التجريبي المستخدم في الاختبارات)

```yaml
provider: mock
origins:
  - http://mock.local
  - http://127.0.0.1:3000
  - http://localhost:3000
selectors:
  input: "#prompt-textarea"
  send: "#send-button"
  stop: "#stop-button"
  reply_container: ".assistant-reply"
  generating_indicator: ".generating-spinner"
  keep_working_button: "#keep-working-btn"
  pr_button: "#create-pr-btn"
  repository_selector: "#repo-select"
stop_selectors:
  - ".captcha-challenge"
  - ".manual-verification-wall"
  - ".login-wall"
completion:
  stable_ms: 250
  timeout_ms: 30000
capabilities:
  streaming: supported
  agent_mode: supported
  usage_reporting: unsupported
```

### `generic` (مزود عام للتخصيص)

```yaml
provider: generic
origins:
  - http://127.0.0.1:3000
selectors:
  input: "textarea"
  send: "button[type='submit']"
  stop: "button[data-action='stop']"
  reply_container: "[data-role='assistant']"
  generating_indicator: "[data-state='generating']"
stop_selectors:
  - "iframe[src*='captcha']"
  - "[data-verification='required']"
completion:
  stable_ms: 400
  timeout_ms: 45000
capabilities:
  streaming: partial
  agent_mode: unsupported
  usage_reporting: unsupported
```

## 4. كيفية كتابة دليل جديد

1. أنشئ ملف `<provider>.yaml` وفق المخطط أعلاه.
2. أهل `origins` بأصول المزود المعتمدة (تُستخدَم في قائمة مسموح المنشأ).
3. أهل `selectors` بمنتقيات CSS حقيقية تُحدد عناصر واجهة المزود.
4. أهل `stop_selectors` بمنتقيات شاشات التحقق/تسجيل الدخول/الشروط (على الأقل منتقٍ واحد).
5. أهل `completion` بقيم `stable_ms` و `timeout_ms` مناسبة.
6. أهل `capabilities` بقيم صادقة (`supported`/`partial`/`unsupported`/`not_verified`). للمزودين الحقيقيين غير المحقّق، استخدِم `not_verified` واترك الدليل معطلًا افتراضيًا مع ملف README يوضح متطلبات التحقق من الشروط.

## 5. التحقق من صحة الدليل (Validation)

دالة `validate_adapter_yaml(yaml_content)` في `adapters.py`:
- تحلل YAML عبر `yaml.safe_load`.
- ترفض الجذر غير الكائن.
- تُvalidate ضد `ADAPTER_JSON_SCHEMA` عبر `jsonschema`.
- تتحقق من أن `provider` في المستند يطابق المزود المسجل.
- ترفع `AdapterValidationError` مع وصف الخطأ عند الفشل.

مثال استخدام:
```python
from integrations.browser_bridge.adapters import validate_adapter_yaml, AdapterValidationError

try:
    parsed = validate_adapter_yaml(yaml_text)
except AdapterValidationError as exc:
    # تعامل مع خطأ الصيغة أو المخطط
    ...
```

## 6. السجل (Adapter Registry)

`AdapterRegistry` يدير إصدارات متعددة لكل مزود مع الاسترجاع (rollback):

| العملية | المعنى |
|---|---|
| `register(provider, yaml_content)` | يُvalidate ويُسجل إصدارًا جديدًا ويجعله نشطًا. |
| `get_active(provider)` | يعيد الدليل النشط حاليًا للمزود. |
| `list_versions(provider)` | يعيد كل الإصدارات المسجلة للمزود. |
| `run_selector_test(provider, dom_selectors, candidate_yaml=None)` | يعيد خريطة `{اسم_المنتقي: bool}` توضح ما إذا كان كل منتقي موجودًا في `dom_selectors`. |
| `auto_repair(provider, proposed_yaml, live_dom_selectors)` | يُطبق الدليل المقترح فقط إذا نجح كل منتقي في اختبار المنتقي الحي؛ برفع خطأ. |
| `rollback(provider, target_version=None)` | يُرجع إلى الإصدار السابق (أو إصدار معين). |

## 7. اختبار المنتقي (Selector Test)

`run_selector_test` يقارن كل منتقي CSS في الدليل بمجموعة `dom_selectors` الحالية للعلامة (مجموعة من السلاسل التي تُحدّدها الجسر لكل علامة). يُعتبر المنتقي ناجحًا إذا كان نصه موجودًا في المجموعة. يُستخدم هذا في:
- معالج الأمر `selector_test` في الجسر (إرجاع `{ok, selectors, state}`).
- `auto_repair`: يُطبق الإصلاح فقط إذا نجح كل منتقي.

## 8. الإصلاح التلقائي والاسترجاع (Auto-Repair & Rollback)

- `auto_repair` لا يُطبق دليلاً مقترحًا إلا إذا نجح كل منتقي في اختبار المنتقي المباشر على الصفحة الحية. إذا فشل أي منتقي، تُرفع `AdapterValidationError` تُذكر المنتقيات الفاشلة ولا يُجري أي تغيير.
- كل دليل مُسجل يُصبح إصدارًا جديدًا (رقم إصدار متزايد). يمكن الرجوع إلى إصدار سابق عبر `rollback` (الإصدار السابق افتراضيًا، أو إصدار محدد).
- يتم حفظ التغيير كإصدار جديد يمكن استرجاعه.

## 9. الاختبار (Testing)

يغطي مجموعة الاختبارات في `tests/` (و `scripts/check.js`) ما يلي:
- صحة schema: دليل صالح يمر، ودليل ناقص الحقول أو بقيم غير مسموحة يُرفض بـ `AdapterValidationError`.
- اختبار المنتقي: منتقيات موجودة تنجح، ومنتقيات مفقودة تفشل.
- `auto_repair`: يُطبق فقط عند نجاح كل منتقي؛ يُرفض عند فشل أي منتقي.
- `rollback`: يُرجع إلى الإصدار السابق بنجاح؛ يُرفض عند عدم وجود إصدار سابق.
- قدرات الصدق: `usage_reporting` فقط `unsupported`؛ كل قدرة بواحدة من القيم الأربع.

## 10. مزودين حقيقيين

المزودون الحقيقيون (غير `mock`/`generic`) يُسcaffold كملفات معطلة مع قدرات `not_verified` وملف README يوضح شرط التحقق من الشروط (SPEC §3.1 — شروط المزود خاصة بكل مزود والمالك مسؤول عن الامتثال). لا يُفعّل أي مزود حقيقي افتراضيًا.

لاcrets ولا قيم مباشرة حية في هذا المستند.
