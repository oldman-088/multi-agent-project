# البروتوكول — NEXUS AGENT OS (`docs/PROTOCOL.md`)

> يوثق هذا المستند بروتوكولي الاتصال في النظام المُسلَّم: **جسر المتصفح ↔ المستخدم النص (المتصفح)** و **الواجهة الخلفية ↔ جسر المتصفح**، مع المخططات جية، والحالات، والأوامر، ورموز الإغلاق (close codes). يصف كلwadعاء ما تم تنفيذه واختباره فقط؛ لا يُدَّعى أي ميزة غير مُسلَّمة. المرجع: `docs/SPEC.md` (§3 القيود، §4.4 واجهة الاتصال، §6 Phase 1 الجسر والمستخدم النص). العقود المرتبطة: `docs/API.md` و `docs/ORCHESTRATION.md` و `docs/ACCEPTANCE.md`. execution في `integrations/browser_bridge/protocol.py` و `integrations/browser_bridge/service.py` و `integrations/userscript/nexus_bridge.user.js` و `backend/app/connections/{base,providers}.py`.

## 1. نظرة عامة

### تشغيل مدخل الجسر المحلي

يشغّل `python -m integrations.browser_bridge.src.app` خادم ASGI منفصلًا على `127.0.0.1:8765` فقط. يمكن ضبط `NEXUS_BRIDGE_PORT`، و`NEXUS_BRIDGE_ALLOWED_ORIGINS` (قائمة Origins مفصولة بفواصل)، و`NEXUS_MIN_USERSCRIPT_VERSION` من البيئة. لا يقبل الجسر Origin مفقودًا أو غير مدرج؛ يجري التحقق قبل قبول WebSocket (مصافحة بأصل غير مدرج تُرفض بلا ترقية)، ثم تُطابق قيمة `origin` في **كل** إطار مع ترويسة المصافحة نفسها — لا في أول إطار فقط. يبدأ الاتصال بإطار HEARTBEAT يتضمن `device_id` و`device_token` و`userscript_version`؛ لا تُرسل هذه القيم في سجلات التشغيل. بعد المصادقة يرد الجسر بـ `HEARTBEAT_ACK` (ويتضمّن `session_token` و`session_id` و`state` و`queue_length`) ويعيد ACK لكل نبضة لاحقة. الإطار غير المدعوم ينتج رسالة `ERROR` من دون تنفيذ أمر.

يضيف المشغّل ما يجعله خدمة جسر كاملة قائمة بذاتها (§6.1.3): مصافحة اقتران فوق المقبس نفسه (`PAIR_START` ثم `PAIR`) للتثبيت المستقل، وإعادة التحقق من الجلسة في **كل** إطار (إلغاء الجهاز يُغلق المقبس بـ `4408`، ورمز جلسة منتهٍ يُغلقه بـ `4401`، ولا يحتاج المنتظِر إعادة اتصال ليُطرد)، وردّ `ADAPTER` على `GET_ADAPTER` من السجل الحي للأدلة، وطابور انتظار لكل علامة مع إعادة سحب بعد إعادة الاتصال. أمّا `origin` في أي إطار فلا يجوز أن يخالف أصل المصافحة قبل القبول أو بعده (`4403`). يخدم الجسر أيضًا فحصي صحة محليين: `GET /health` (عدّادات وحالات فقط) و`GET /diagnostics/logs` (ذيل سجل التشغيل: معرّفات وأطوال ومدد فقط).

يجب أن يضبط المستخدم النص `nexus_device_id` و`nexus_device_token` بعد الاقتران. Origin الافتراضي في التطبيق هو `http://mock.local` للتطوير المحلي؛ يجب إضافة Origin المزود المحدد صراحة عبر `NEXUS_BRIDGE_ALLOWED_ORIGINS`، وليس تعطيل التحقق.

يوجد مجموعتا اتصال:

| المجموعة | الأطراف |urpose |
|---|---|---|
| الجسر ↔ المستخدم النص | `LocalBrowserBridge` (منفذ محلي) ↔ `nexus_bridge.user.js` (Tampermonkey/Violentmonkey) | إرسال المطالبات وتنفيذ أوامر وضع الوكيل عبر علامة المتصفح الخاصة بالمالك. |
| الواجهة الخلفية ↔ الجسر | FastAPI (`BrowserSessionConnection`) ↔ `LocalBrowserBridge` | استدعاء الجسر كوسيط للاتصال بالنموذج عبر المتصفح (`kind="browser_session"`). |

**إصدار البروتوكول:** `PROTOCOL_VERSION = "1.0"` (المستخدم النص يرسله في مصافحة WebSocket؛ الجسر يرفض الإصدارات الأقدم برمز الإغلاق `4426`).

**الربط الأمني:** يرتبط الجسر حصريًا بحلقة الاسترجاع (`127.0.0.1` أو `::1` — `validate_loopback_bind`). لا يوجد نقطة نهاية غير مصادق عليها للتحكم في المتصفح. يُتحقق من `Origin` في كل مصافحة WebSocket ضد قائمة مسموح (`allowed_origins`)، وتُطلَب بيانات اعتماد الجهاز المزدوجة.

---

## 2. الاقتران (Pairing)

قبل أي اتصال WebSocket، يتم الاقتران مرة واحدة لكل جهاز:

1. الواجهة الخلفية / الجسر يُصدر رمز اقتران قصير العمر عبر `start_pairing` (8 أحرف من الأحرف الكبيرة والأرقام، TTL 300 ثانية، صالحة للاستخدام مرة واحدة).
2. المستخدم النص يرسل الرمز عبر `complete_pairing` مع `origin` وإصدار المستخدم النص.
3. الجسر يتحقق من الرمز (غير مستهلك، غير منتهي الصلاحية، ينتمي للمؤسسة نفسها) ومن `origin` ومن الإصدار الأدنى للمستخدم النص.
4. عند النجاح، يُissued device credential (عشوائي، يُخزّن مجزأً بـ SHA-256) ورمز جلسة قصير العمر يُجدّد عبر النبض (heartbeat).
5. الإلغاء فوري (`revoke_device`) ويُغلق المقبس ويُعلّم العلامات بـ `DISCONNECTED`.

أخطاء مصافحة الاقتران تُترجم إلى رموز إغلاق WebSocket (القسم 4).

---

## 3. رموز الإغلاق (Close Codes)

يُستخدم الجسر هذه الرموز عند رفض أو إنهاء اتصال WebSocket:

| الرمز | المعنى | السبب |
|---|---|---|
| `4400` | `CLOSE_INVALID_FRAME` | إطار JSON تالف. |
| `4401` | `CLOSE_BAD_CREDENTIAL` | رمز اقتران غير صالح / مستخدم مسبقًا / منتهي الصلاحية / بيانات اعتماد جهاز غير صالحة. |
| `4403` | `CLOSE_ORIGIN_REFUSED` | `Origin` غير موجود في قائمة المسموح بها للجسر. |
| `4404` | `CLOSE_NOT_REGISTERED` | الجهاز غير مسجل (لا يوجد `device_id` مطابق). |
| `4408` | `CLOSE_REVOKED` | اعتماد الجهاز تم إلغاؤه. |
| `4425` | `CLOSE_PROTOCOL_UNSUPPORTED` | إصدار بروتوكول غير مدعوم أو إطار لا يطابق إصدار البروتوكول. |
| `4426` | `CLOSE_SCRIPT_TOO_OLD` | إصدار المستخدم النص أقل من الحد الأدنى (`NEXUS_MIN_USERSCRIPT_VERSION`، افتراضيًا `1.0.0`). |

جميع الرموز معرفة في `integrations/browser_bridge/protocol.py`.

---

## 4. حالات جلسات المتصفح (Bridge Session States)

آلة حالة كل علامة (`TabSession.state`):

| الحالة | المعنى |
|---|---|
| `DISCONNECTED` | غير متصل (مثلًا بعد الإلغاء). |
| `PAIRING_REQUIRED` | يحتاج اقتران قبل أي اتصال. |
| `CONNECTING` | جاري إنشاء اتصال WebSocket. |
| `CONNECTED` | متصل ولكن غير مصادق بعد. |
| `AUTHENTICATED` | مصادق (بيانات اعتماد الجهاز صالحة). |
| `READY` | جاهز لاستقبال المطالبات والأوامر. |
| `BUSY` | معالجة مطالبة نشطة (قفل العلامة، `in_flight=1`). |
| `WAITING_FOR_USER` | ينتظر intervention بشري (تحقق/تسجيل دخول/جدار شروط). |
| `RATE_LIMITED` | العلامةبلغت حد معدل المزود. |
| `SESSION_EXPIRED` | انتهت جلسة المتصفح. |
| `PROVIDER_UNAVAILABLE` | المزود غير متاح. |
| `ERROR` | حالة خطأ عامة. |

تُبلغ حالات صفحة الوكيل (`TabSession.agent_page_state`) بجانب حالات الجسر:

| حالة الصفحة | المعنى |
|---|---|
| `ready` | الصفحة جاهزة. |
| `generating` | الصفحة تولد ردًا. |
| `idle` | الصفحة خاملة. |
| `keep_working_visible` | زر "الاستمرار" ظاهر. |
| `tool_call_limit` | بلوغ حد استدعاءات الأدوات. |
| `pr_ready` | طلب السحب جاهز. |
| `needs_human` | يحتاج تدخلًا بشريًا. |
| `offline` | الجهاز غير متصل / تم إلغاؤه. |

---

## 5. أوامر وضع الوكيل (Agent Commands)

يدعم الجسر الأوامر التالية عبر `execute_command` (واجهة `AgentModeConnection`):

| الأمر | المعنى | مسموح أثناء `WAITING_FOR_USER`؟ |
|---|---|---|
| `new_session` | جلسة جديدة (مسح آخر رد). | لا |
| `submit` | إرسال مطالبة وبدء التوليد. | لا |
| `keep_working` | الانتقال إلى حالة `pr_ready`. | لا |
| `stop` | إيقاف الإنتاج / العودة إلى `idle`. | **نعم** |
| `read_last_reply` | قراءة آخر رد مخزّن. | **نعم** |
| `selector_test` | اختبار منتقياتadapter الحية. | **نعم** |
| `select_repo` | اختيار المستودع. | لا |
| `create_pr` | إنشاء طلب سحب. | لا |
| `close_feedback` | إغلاق حلقة التغذية الراجعة. | لا |

أوامر القراءة والإيقاف (`stop`، `read_last_reply`، `selector_test`) فقط هي المسموح بها أثناء `WAITING_FOR_USER` (SPEC §6 Phase 1.4 و §13.3). كل أمر آخر يُرفض بـ `USER_ACTION_REQUIRED`.

---

## 6. مخططات الرسائل (Message Schemas)

### 6.1 المستخدم النص → الجسر (إطارات WebSocket)

جميع الإطارات JSON وتحتوي على `protocol_version` و `type`:

**`HEARTBEAT`** (تُرسل عند الفتح):
```json
{
  "protocol_version": "1.0",
  "type": "HEARTBEAT",
  "device_id": "<paired_device_id>",
  "device_token": "<device_credential>",
  "userscript_version": "1.0.0",
  "origin": "<window.location.origin>",
  "state": "READY" | "WAITING_FOR_USER"
}
```

`device_id`, `device_token`, and `userscript_version` are required; missing fields close the accepted socket with `4401` (`Missing device credentials`). The `origin` field must exactly match the WebSocket handshake `Origin` header; a mismatch closes with `4403`. An unsupported protocol version closes with `4425`; a userscript version below the configured minimum closes with `4426`.

**`VERIFICATION_REQUIRED`** (عند اكتشاف شاشة تحقق — SPEC §5.2 hard boundary):
```json
{
  "protocol_version": "1.0",
  "type": "VERIFICATION_REQUIRED",
  "request_id": "<frame.request_id أو null>",
  "reason": "Interactive verification or login required in user tab."
}
```
لا يتفاعل المستخدم النص مع التحقق أبدًا؛ يوقف ويعيد السيطرة إلى الإنسان.

**`SEND_MESSAGE`** (الجسر → المستخدم النص، كتابة المطالبة في حقل الإدخال):
```json
{
  "type": "SEND_MESSAGE",
  "selector": "<css selector لحقل الإدخال>",
  "prompt": "<نص المطالبة>",
  "request_id": "<req_id>"
}
```

**`ADAPTER_BROKEN`** (المستخدم النص → الجسر عند فقدان منتقي):
```json
{
  "protocol_version": "1.0",
  "type": "ADAPTER_BROKEN",
  "request_id": "<req_id>",
  "reason": "Selector missing: <selector>"
}
```

### 6.1.1 إطارات المستخدم النص المُنفَّذة في `integrations/userscript/src/`

الحزمة المبنية من `integrations/userscript/src/` (وهي المصدر؛ `nexus_bridge.user.js` بقي كنسخة أولية منفصلة) ترسل الإطارات التالية، وكلها `protocol_version: "1.0"` (يفرضها `src/security/schema.ts`):

| الإطار | الحقول | متى |
|---|---|---|
| `HEARTBEAT` | `device_id`, `device_token`, `userscript_version`, `origin`, `state` | عند كل فتح مقبس، ثم كل `intervalMs` (افتراضي 15s). |
| `PAGE_STATE` | `state`, `generating`, `stop_selectors_present`, `title`, `url` | بعد كل تغيّر طور وعند كل إعادة فتح. |
| `GET_ADAPTER` | `provider` | عند كل فتح/إعادة فتح، ليصدر الجسر أحدث دليل. |
| `RESPONSE_DELTA` | `request_id`, `delta`, `characters` | أثناء التوليد، لكل تغيّر في حاوية الرد عبر `MutationObserver`. |
| `RESPONSE` | `response` (الكائن الكامل في §6.2) | مرة واحدة فقط لكل طلب، من مدير الطلبات (`onResponse` هو المسار الوحيد للخادم). |
| `ADAPTER_BROKEN` | `request_id`, `reason` (محدود، بلا مُنتقي ولا نص صفحة) | عند فشل `SELECTOR_NOT_FOUND` أو رفض دليل ورد من الجسر. |
| `VERIFICATION_REQUIRED` | `request_id: null`, `reason` | عند `USER_ACTION_REQUIRED`: تعيد السيطرة للإنسان ولا تتفاعل مع التحقق. |
| `AGENT_COMMAND_RESULT` | `command_id`, `command`, `ok`, `state`, `data`, `error` | ردًّا وحيدًا على كل إطار `AGENT_COMMAND` (§6.1.2). |

الأخطاء المنمّطة الثمانية (`SELECTOR_NOT_FOUND`, `SEND_FAILED`, `GENERATION_TIMEOUT`, `SESSION_EXPIRED`, `RATE_LIMITED`, `USER_ACTION_REQUIRED`, `TOOL_CALL_LIMIT`, `UNCERTAIN_SUBMISSION`) تُنقل إمّا كـ `RESPONSE.error.code` أو كإطار `EVENT` بالحقل `code`. `UNCERTAIN_SUBMISSION` تُرسل مرة واحدة فقط ولا يُعاد الإرسال تلقائيًا أبدًا (`src/core/request-manager.ts`).

إطارات `GET_ADAPTER` و`RESPONSE` و`RESPONSE_DELTA` و`PAGE_STATE` و`EVENT` و`ACK` و`AGENT_COMMAND_RESULT` و`LOG` مُنفَّذة في `integrations/browser_bridge/src/app.py`؛ والإطار غير المعروف يظل يردّ `ERROR {code: "UNSUPPORTED_FRAME"}` دون تنفيذ أي أمر. `GET_ADAPTER` يُجاب بدليل المُزوِّد النشط من `AdapterRegistry` بالحقول التي يقبلها `src/security/schema.ts`: `{provider, version, yaml}` (ويضيف لها `selector_schema` و`completion_rules` و`capabilities`)؛ ومزوّد غير معروف يُجاب بـ `ERROR {code: "ADAPTER_NOT_FOUND"}` مع إبقاء الاتصال مفتوحًا، فيعمل المستخدم النص بالدليل المُضمَّن في الحزمته.

### 6.1.2 إطار أوامر وضع الوكيل (`AGENT_COMMAND`)

الجسر يطلب من التبويب تنفيذ أمر من أوامر وضع الوكيل (§5) عبر إطار واحد:

```json
{
  "protocol_version": "1.0",
  "type": "AGENT_COMMAND",
  "command_id": "<معرّف فريد للأمر>",
  "command": "new_session | submit | keep_working | stop | read_last_reply | selector_test | select_repo | create_pr | close_feedback",
  "arguments": { "repo": "<repo>", "prompt": "<نص>", "request_id": "<id>", "idempotency_key": "<key>" }
}
```

`command_id` و`command` مطلوبان. قيم `arguments` نصوص فقط، كل قيمة محدودة الطول (`prompt` حتى 120{,}000 محرفًا، وبقية الوسائط حتى 2{,}000)، وأسماء الوسائط معرّفات snake_case فقط؛ أي إطار مخالف يُرفض دون لمس الصفحة (`src/security/schema.ts::validateCommandArguments`).

الجواب إطار واحد لكل أمر:

```json
{
  "protocol_version": "1.0",
  "type": "AGENT_COMMAND_RESULT",
  "command_id": "<معرّف فريد للأمر>",
  "command": "keep_working",
  "ok": true,
  "state": "pr_ready",
  "data": { "pr_url": "https://github.com/owner/repo/pull/1" },
  "error": null
}
```

عند الفشل يكون `ok`‏ `false` و`error`‏ `{ "code": "<رمز خطأ منمّط>", "message": "<تفصيل محدود>" }`. كل أمر يُنفَّذ عبر منتقيات دليل الموفّر وواجهة الصفحة المرئية فقط (`src/core/agent-commands.ts`): `keep_working` ينقر زرّ "متابعة"، و`create_pr` ينقر زرّ "إنشاء طلب سحب" ويعيد عنوان الطلب المنشور في الصفحة، و`select_repo` يختار المستودع من منتقي الصفحة، و`stop` ينقر زرّ الإيقاف ويُلغي الطلب الجاري مرة واحدة.

الأوامر القراءة فقط (`read_last_reply`، `selector_test`) وزرّ `stop` مسموح بها أثناء `WAITING_FOR_USER`؛ وكل أمر آخر يُرفض بـ `USER_ACTION_REQUIRED` وتُرسل معه `VERIFICATION_REQUIRED`، فلا تتفاعل الصفحة مع شاشة تحقق أو تسجيل دخول أبدًا.


### 6.1.3 طابور الانتظار لكل علامة والسحب من جديد (re-pull)

لكل علامة طابور `pending` بحدّ `MAX_QUEUED_PROMPTS_PER_TAB`؛ تُضاف المطالبة إلى الطابور **قبل** أخذ قفل العلامة، فلا تُفقد حين تكون العلامة مشغولة أو مقبسها مغلق:

| الإطار | الاتجاه | الحقول | الدلالة |
|---|---|---|---|
| `PAIR_START` | المستخدم النص → الجسر | — | طلب رمز اقتران لمرة واحدة (في التثبيت المستقل؛Origin المؤسسة من الرمز نفسه لا من الإطار). |
| `PAIR` | المستخدم النص → الجسر | `code`, `userscript_version`, `terms_acknowledged` | إتمام الاقتران فوق المقبس؛ الرد `PAIRING_RESULT` بـ `{ok, device_id, device_token, session_id, session_token, provider}`. بدون `terms_acknowledged: true` يردّ `ERROR {code: "TERMS_NOT_ACKNOWLEDGED"}` ثم `4401`. |
| `ENQUEUE` | المستخدم النص → الجسر | `prompt`, `idempotency_key`, `connection_id` | إضافة مطالبة إلى طابور هذه العلامة من مقبس مصادَق عليه؛ البديل الخادمي لها هو `send_prompt`. الطابور الممتلئ يردّ `ERROR {code: "QUEUE_FULL"}`. |
| `PENDING` | الجسر → المستخدم النص | `session_id`, `queue_length`, `prompts[]` | جرد الطابور: `request_id` ومفتاح التراجع والحالة والموضع وعدد المحاولات وعدد المحارف المجمَّعة والعمر — بلا نص المطالبة أبدًا. |
| `SEND_MESSAGE` | الجسر → المستخدم النص | `request_id`, `prompt`, `idempotency_key`, `selector`, `queue_position`, `queue_length`, `attempt`, `replayed?` | تسليم مطالبة واحدة؛ واحدة فقط في flight لكل علامة (§8). |
| `ACK` | المستخدم النص → الجسر | `request_id` | العلامة تسلّمت المطالبة: تُعلَّم `generating` ولا تُعاد إرسالها بعد إعادة الاتصال. `request_id` غير معروف يردّ `ERROR {code: "UNKNOWN_REQUEST_ID"}`. |
| `PULL` | المستخدم النص → الجسر | — | اطلب المطالبة التالية؛ إن لم تكن هناك واحدة صالحة يردّ الجسر جرد `PENDING`. |
| `RESPONSE_DELTA` | المستخدم النص → الجسر | `request_id`, `delta`, `characters` | مقاطع البث تُجمَّع بحدّ `MAX_RESPONSE_CHARS` وتُستعمل إن جاء `content` فارغًا في `RESPONSE`. |
| `RESPONSE` | المستخدم النص → الجسر | `response` (§6.2) | يُسقط المطالبة من الطابور ويُطلق المنتظر في `send_prompt`، ويحدّث `last_reply`. |
| `EVENT` | المستخدم النص → الجسر | `request_id`, `code`, `detail` | خطأ منمّط من الصفحة (§7): يُسقط المطالبة ويجعل النداء المنتظر يرفعه كما لو جاء من المسار REST؛ `USER_ACTION_REQUIRED` ينقل العلامة إلى `WAITING_FOR_USER`. |
| `LOG` | المستخدم النص → الجسر | `level`, `message` | سطر من نص المستخدم النص؛ يُبقي الجسر نسخة منقَّحة محدودة الطول في سجل العلامة فقط. |

قواعد الطابور (كلها مثبتة في `tests/test_browser_bridge_app.py` و`tests/e2e/spec_bridge_ws_journey.spec.ts`):

1. **واحدة في flight**: رأس الطابور فقط هو القابل للتسليم؛ لذلك `queue_position` رقم حقيقي لا عدّاد انتظار.
2. **إعادة السحب محدودة**: عند إعادة الاتصال يُعاد تسليم رأس الطابور الذي لم يصله `ACK` مرة واحدة، بـ `replayed: true` و`attempt` مُحدَّث؛ بعد `MAX_PENDING_DELIVERY_ATTEMPTS` أو `PENDING_TTL_SECONDS` تُستكمل المطالبة بـ `GENERATION_TIMEOUT`.
3. **ما بعد `ACK` مُقدَّس**: مطالبة اعترفت بها العلامة هي في عهدة صفحة المزوّد؛ الجسر لا يعيد إرسالها (§9).
4. **التراجع يحمي من التكرار**: إذا وصل الجواب قبل أن يصل المنادي، يُعاد له الجواب المخزَّن دون لمس الصفحة ثانية.
5. **إثبات الجلسة لكل إطار**: `renew_session` يفحص الإلغاء وانتهاء رمز الجلسة عند كل إطار، و`validate_session` يطلب `bst_` (أو اعتماد الجهاز) حين يحمله الإطار.
6. **الرفض جواب، والإبطال إغلاق.** قبل أن تُربط الجلسة بالعلامة تُجاب الرفضيات بإطار `ERROR` وتبقى القناة مفتوحة ليعيد النص المحاولة بصيغة صحيحة: `4404` لجهاز لم يقترن بهذا المشغّل، و`4401` لرمز جلسة لا يطابق الجلسة المربوطة، و`TERMS_NOT_ACKNOWLEDGED` و`PAIRING_CODE_REQUIRED` و`UNKNOWN_REQUEST_ID` و`QUEUE_FULL` و`ADAPTER_NOT_FOUND` و`UNSUPPORTED_FRAME` لبق الحالات. بعد الربط يفشل إطارٌ لم يعد يُثبت الجلسة فيُنهي الاتصال برمز الإبطال نفسه: `4408` عند إلغاء الجهاز، و`4401` عند انتهاء نافذة النبض، و`4403` عند اختلاف الأصل، و`4425` عند إصدار أسفل الحدّ. مصافحة اقتران فاشلة تُغلق هي الأخرى (`4401`/`4425`) لأنه لا جلسة تُعاد تجربتها بعد.

### 6.2 الجسر → الواجهة الخلفية (استجابة طبيعية)

`NormalizedBridgeResponse` (SPEC §6 Phase 1.5):

```json
{
  "request_id": "req_...",
  "idempotency_key": "...",
  "connection_id": "conn_...",
  "kind": "browser_session",
  "provider_instance": "mock",
  "status": "completed | failed | cancelled | uncertain",
  "content": "...",
  "attachments": [],
  "usage": null,
  "error": null,
  "duration_ms": 0,
  "queue_position": 0
}
```

ملاحظات:
- `usage` دائمًا `null` لجلسات المتصفح (SPEC §3.3 — لا تُبتكر مقاييس استخدام).
- `error` يحتوي على `{code, message}` عند الفشل؛ أما عند النجاح فهو `null`.
- `status="uncertain"` يُستخدم عند إعادة تحميل الصفحة أثناء التوليد، مع `error.code="UNCERTAIN_SUBMISSION"` وعدم إعادة الإرسال تلقائيًا.

### 6.3 الواجهة الخلفية ↔ الجسر (عبر `BrowserSessionConnection`)

الواجهة الخلفية تستدعي الجسر مباشرة (ليست عبر WebSocket عام):
- `send_prompt(session_id, connection_id, prompt, idempotency_key, simulated_delay_ms)` → `NormalizedBridgeResponse`.
- `execute_command(session_id, command, arguments)` → `AgentCommandResult`.
- `agent_state(session_id)` → `AgentPageState`.
- `health(session_id)` → `ConnectionHealth` (`healthy` إذا كانت الحالة `READY` أو `BUSY`).

تنفذ `BrowserSessionConnection.generate` الاستدعاء عبر الجسر وتربط النتيجة بـ `GenerationResult` (`kind="browser_session"`، `usage=None`).

---

## 7. أخطاء التنفيذ (Bridge Error Codes)

تُرفع أخطاء من نوع `BridgeExecutionError` أثناء التشغيل في علامة المتصفح:

| الرمز | المعنى |
|---|---|
| `SELECTOR_NOT_FOUND` | منتقي مطلوب (الإدخال / الإرسال / حاوية الرد) غير موجود في واجهة العلامة الحالية. |
| `SEND_FAILED` | فشل إرسال المطالبة. |
| `GENERATION_TIMEOUT` | انقضى مهلة التوليد. |
| `SESSION_EXPIRED` | انتهت جلسة المتصفح. |
| `RATE_LIMITED` | العلامةبلغت حد معدل المزود. |
| `USER_ACTION_REQUIRED` | يحتاج تدخلًا بشريًا (علامة في `WAITING_FOR_USER` أو أمر محظور خلالها). |
| `TOOL_CALL_LIMIT` | بلوغ حد استدعاءات الأدوات. |
| `UNCERTAIN_SUBMISSION` | إعادة تحميل الصفحة أثناء التوليد؛ إعادة الإرسال التلقائي محظورة. |

---

## 8. الحدود (Limits)

| الحد | القيمة | المصدر |
|---|---|---|
| الحد الأقصى لحجم المطالبة | 120,000 حرف | `MAX_PROMPT_CHARS` |
| الحد الأقصى لحجم الرد | 200,000 حرف | `MAX_RESPONSE_CHARS` |
| عدد الأحداث المحتفظ بها لكل علامة | 50 حدثًا | `MAX_TAB_EVENTS` |
| مدة صلاحية رمز الاقتران | 300 ثانية | `PAIRING_TTL_SECONDS` |
| الطلب المتزامن لكل علامة | طلب واحد في flight | `asyncio.Lock` لكل علامة، `max_concurrency=1` |
| سعة طابور الانتظار لكل علامة | 20 مطالبة | `MAX_QUEUED_PROMPTS_PER_TAB` |
| محاولات تسليم مطالبة في الطابور | 3 | `MAX_PENDING_DELIVERY_ATTEMPTS` |
| بقاء المطالبة في الطابور بلا جواب | 300 ثانية | `PENDING_TTL_SECONDS` |
| صلاحية رمز الجلسة بلا نبضة | 300 ثانية | `SESSION_TOKEN_TTL_SECONDS` |
| أطول نص يُقبل من إطار غير موثوق | 8,000 محرف | `MAX_FRAME_TEXT_CHARS` |
| ذيل سجل التشغيل عبر `GET /diagnostics/logs` | 200 سطر | `MAX_DIAGNOSTIC_LOG_ROWS` |

---

## 9. مطابقة التراجع (Idempotency) وعدم الإعادة التلقائية

تحمل كل مطالبة مفتاح تراجع (`idempotency_key`). إذا كان المفتاح مسجلًا مسبقًا، يُعاد الرد المخزّن بدون إعادة الإرسال. بعد انقطاع الاتصال أو إعادة تحميل الصفحة، إذا كانت حالة الإرسال غير مؤكدة، يُبلّغ عن `UNCERTAIN_SUBMISSION` ويُعرض على المالك لاتخاذ القرار؛ لا تُعيد النظام الإرسال تلقائيًا أبدًا.

إعادة السحب في §6.1.3 لا تُناقض هذا القيد: الجسر يُعيد **تسليم** مطالبة إلى علامة لم تُقرّ بأنها تسلّمتها (`ACK`) إطلاقًا — أي أن النص لم يُكتب في صفحة المزوّد بعد — ولا يُعيد إرسال أي مطالبة معترَف بها. الحدّ بثلاث محاولات و300 ثانية، وبعد ذلك يفشل الطلب بـ `GENERATION_TIMEOUT` بدل أن يعلَّق.

---

## 10. ما لا يفعله البروتوكول (حدود الأمن)

بما يتطابق مع SPEC §3.1 و §3.2:
- لا يُلمس ملفات تعريف الارتباط، ولا كلمات المرور، ولا الرموز، ولا قواعد بيانات المتصفح.
- لا يُدور الهوية، ولا يُتفاعل مع شاشات التحقق/تسجيل الدخول/الشروط.
- كل حركة مرور bound للمزود تأتي من علامة المالك المسجلة دخولها عبر واجهة مرئية فقط.
- عدادات `cookies_accessed`، `verification_interactions`، `identity_rotations` تبقى صفرًا إلى الأبد.
- لا تُسجل محتوى المطالبات/الردود من الجسر؛ تُسجل فقط المعرفات والأطوال والمدد والحالات.

لاcrets ولا قيم مباشرة حية في هذا المستند.
