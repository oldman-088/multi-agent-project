# تصميم النظام — NEXUS AGENT OS (`docs/SYSTEM_DESIGN.md`)

> يصف هذا المستند التصميم الفعلي للنظام المُسلَّم في `backend/` و `frontend/` و `orchestrator/` و `integrations/`، استنادًا إلى `docs/SPEC.md` ومتوافقًا مع العقود `docs/API.md` و `docs/ORCHESTRATION.md` و `docs/ACCEPTANCE.md`. كل مكون موصَف هنا مُنفَّذ ومغطى باختبارات ناجحة؛ لا يُدَّعى أي ميزة غير مُسلَّمة. اللغة عربية مع الاحتفاظ بالمصطلحات التقنية وأسماء المسارات والمسارات البرمجية بالإنجليزية.

## 1. نظرة عامة على التصميم

يُبنى النظام من أربع شرائح تتفاعل عبر واجهات محددة:

1. **الواجهة الخلفية (`backend/`)** — تطبيق FastAPI أحادي نمطي (modular monolith) يقدم REST على `/api` و WebSocket على `/ws/runs/{run_id}`.
2. **الواجهة الأمامية (`frontend/`)** — تطبيق صفحة واحدة React 18 + TypeScript + Vite، يصل إلى الشبكة حصريًا عبر `src/api/client.ts`.
3. **محرك التنسيق (`orchestrator/`)** — مفسد ومدقق سجل المهام المشترك ومحرك تنفيذ المهام.
4. **التكاملات (`integrations/`)** — جسر المتصفح المحلي، مستخدم النص (Tampermonkey)، أدلة مزودي الخدمة YAML.

## 2. الرسم البياني للمكونات (Mermaid)

```mermaid
flowchart TD
    subgraph UI ["واجهة المستخدم (React 18 + Vite)"]
        A[App.tsx] --> B[صفحات: Agents/Chat/Runs/Approvals/Connections]
        B --> C[عميل API واحد: src/api/client.ts]
    end

    subgraph API ["الواجهة الخلفية (FastAPI)"]
        C -->|/api| D[الراوترات: auth / agents / runs / connections / ops / conformance]
        D --> E[الخدمات: الأحداث، بوابة الأدوات، سياسات الإجراء، الربط]
    end

    subgraph DB["قاعدة البيانات (SQLite WAL / PostgreSQL متوافق)"]
        E --> F[النماذج: منظمات، مستخدمين، جلسات، اتصالات، أجهزة متصفح، مهام، أحداث، تدقيق]
    end

    subgraph RT["وقت التشغيل (Native ReAct)"]
        E --> G[تشغيل المهام، نقاط التفتيش، الموافقات، الإيقاف الطارئ]
    end

    subgraph BRIDGE["جسر المتصفح المحلي (127.0.0.1:8765)"]
        G -->|BrowserSessionConnection| H[إرسال طلب، تنفيذ أوامر وكيل]
        H --> I[الزوجة: اقتراحرمز، قائمة مسموح بالمنشأ، قفل لكل علامة]
    end

    subgraph USERSCRIPT["مستخدم النص (Tampermonkey)"]
        I -->|WebSocket حلقي فقط| J[علامة المتصفح الخاصة بالمالك]
        J --> K[مزود الذكاء الاصطناعي (متصفح)]
    end

    subgraph ORCH["محرك التنسيق (orchestrator)"]
        L[manifest.py: مخطط المهام بخمسة حقول] --> M[engine.py: تنفيذ DAG متوازٍ، إعادة تخطيط، معبر]
    end

    M -.->|تقارير المهام| E
    C -.->|مهمات| M
```

## 3. تدفق البيانات لطلب جلسة متصفح (دردشة → رد)

```mermaid
sequenceDiagram
    participant U as المستخدم (الواجهة الأمامية)
    participant API as واجهة خلفية (/api/conversations/{id}/messages)
    participant RT as وقت التشغيل Native ReAct
    participant BS as اتصال جلسة المتصفح
    participant BD as جسر المتصفح المحلي
    participant US as مستخدم النص في علامة المالك
    participant P as مزود الذكاء الاصطناعي في العلامة

    U->>API: إرسال رسالة (send_message)
    API->>RT: runtime.start(RunSpec)
    RT->>BS: generate(prompt, idempotency_key)
    BS->>BD: send_prompt عبر قفل العلامة (concurrency=1)
    BD->>US: إطار WebSocket SEND_MESSAGE (حلقة استرجاع فقط)
    US->>P: كتابة الطلب في وعاء الإدخال، إرسال
    P-->>US: رد المزود
    US-->>BD: الرد عبر WebSocket (استجابة محكمة)
    BD-->>BS: NormalizedBridgeResponse (usage=null، status=completed/failed/uncertain)
    BS-->>RT: GenerationResult
    RT->>RT: شطب سلسلة التفكير، إصدار حدث agent.message / agent.stream
    RT->>API: حدث播出 عبر EventBus + مخرج الأحداث (EventOutbox)
    API-->>U: استعادة الأحداث عبر GET /api/runs/{id}/events أو /ws/runs/{id}?after_sequence=N
```

ملاحظات التصميم لهذا التدفق:
- الجسر يرتبط بحلقة الاسترجاع فقط (`127.0.0.1` / `::1`)، وتُتحقَّق من `Origin` في كل مصافحة WebSocket.
- رمز الاقتران قصير العمر (8 أحرف، TTL 300 ثانية)، وبيانات اعتماد الجهاز مُجزأة بـ SHA-256.
- طلب واحد في flight لكل علامة (قفل `asyncio.Lock` لكل علامة، `max_concurrency=1`) — التوسّع بإضافة علامات وملفات، لا بالتداخل على علامة واحدة.
- جلسة المتصفح تُبلِّغ `usage: null` (صراحة SPEC §3.3).
- لا يتم لمس ملفات تعريف الارتباط، ولا تدوير الهوية، ولا التفاعل مع شاشات التحقق (عدادات `cookies_accessed`، `verification_interactions`، `identity_rotations` تبقى صفرًا).

## 4. تدفق البيانات لتشغيل مهمة (create → drive loop →完결)

```mermaid
sequenceDiagram
    participant U as المالك
    participant API as واجهة خلفية (/api/runs)
    participant RT as وقت التشغيل Native ReAct
    participant TG as بوابة الأدوات (Tool Gateway)
    participant EV as خدمة الأحداث + EventBus
    participant WS as WebSocket /ws/runs/{id}

    U->>API: POST /api/runs (directive أو prompt)
    alt الإيقاف الطارئ مفعل
        API-->>U: 423 Locked
    else
        API->>RT: runtime.start(RunSpec)
        RT->>RT: إنشاء سجل Run، نقطة تفتيش (checkpoint)، حدث run.created / run.started
        loop حتى اكتمال أو بلوغ حد الخطوات
            RT->>BS/اتصال محلي: generate(prompt)
            alt استدعاء أداة
                RT->>TG: execute_or_gate (التحقق من مخطط JSON، قائمة السماح، السياسة)
                alt decisión = allow
                    TG-->>RT: المخرجات
                    RT->>EV: حدث tool.execution.completed
                    RT->>RT: تحديث نقطة التفتيش، الاستمرار
                else إذا Entscheidung = ask
                    TG-->>RT: approval_required
                    RT->>API: إنشاء Approval pending
                    RT-->>U:modal موافقة (pending_approval_id)
                    U->>API: POST /api/approvals/{id}/decide
                    API->>RT: runtime.resume (approved/rejected)
                else إذا قرار = deny
                    RT->>EV: حدث run.failed
                    RT-->>U: فشل
                end
            else رد نهائي
                RT->>EV: حدث agent.completed / run.completed
                RT-->>API: RunHandle(status=completed)
                API-->>U: run.completed
            end
        end
    end
    EV->>WS: بث الأحداث مباشرة
    U->>API: GET /api/runs/{id}/events (إعادة تشغيل بالتسلسل after_sequence=N)
```

## 5. تخطيط الدليل والمكونات المسلّمة

### 5.1 `backend/`

```
backend/
  app/
    main.py                 # نقطة دخول FastAPI، /api/health، /ws/runs/{run_id}
    api/
      deps.py               # المصادقة وتفويض الأدوار (SESSION_COOKIE_NAME = nexus_session)
      state.py              # حاوية الخدمات المشتركة (event_service، policy_service، bridge، runtime)
      routes_auth.py        # setup / login / logout / me / register-org / إضافة عضو
      routes_agents.py      # CRUD الوكلاء + الإصدارات غير قابلة للتغيير
      routes_connections.py # الاتصالات، اقتران المتصفح، الأجهزة، أدلة مزودي الخدمة
      routes_runs.py        # المحادثات، الرسائل، المهام، الأحداث، استئناف المتصفح
      routes_ops.py         # الموافقات، سياسات الإجراء، التدقيق، المهام، الإيقاف الطارئ
      routes_conformance.py # مسارات المطابقة للأحداث والأدوات والسياسة والإيقاف الطارئ
    connections/
      base.py               # واجهات ModelConnection / AgentModeConnection (SPEC §4.4)
      providers.py          # BrowserSessionConnection، LocalOllamaConnection، OpenAICompatibleConnection
    core/
      config.py             # إعدادات من متغيرات البيئة (قيم محلية افتراضية)
      security.py           # Argon2id، Fernet، رموز nxjwt/nxs، شطب الأسرار، تنظيف المدخلات
      db.py                 # محرك SQLAlchemy غير متزامن، إنشاء المخطط
    models/
      __init__.py           # نماذج ORM (انظر §6 model)
    runtimes/
      base.py               # بروتوكول AgentRuntime (SPEC §4.5)
      native_react.py       # تشغيل ReAct أصلي مع نقاط التفتيش وكسر الحلقة
    services/
      event_service.py      # كتابة الأحداث في المخرج ومعاد نشرها على EventBus
    tools/
      gateway.py            # سجل الأدوات وبوابة الأدوات المركزية
    events/
      bus.py                # EventBus (النشر/الاشتراك داخل العملية) + EventService
  alembic/
    versions/0001_initial_schema.py   # الهجر الأول القابل للعكس
```

### 5.2 `frontend/`

```
frontend/
  index.html
  vite.config.ts
  tsconfig.json
  src/
    main.tsx
    App.tsx                    # القشرة، شريط navigation، زر الإيقاف الطارئ
    api/
      client.ts                # العميل الوحيد للشبكة؛ API_ENDPOINTS متزامن مع docs/API.md
      client-contract.test.ts  # اختبار العقد الثلاثي (الوثيقة ↔ العميل ↔ FastAPI OpenAPI)
      client.test.ts
    i18n/
      translations.ts          # ar (افتراضي RTL)، en (LTR)، fa (RTL) بدون مفاتيح مفقودة
      context.tsx              # سياق اللغة والاتجاه والسمة؛ يضبط lang/dir على <html>
    pages/
      Agents.tsx / Agents.test.tsx
      Chat.tsx / Chat.test.tsx
      Runs.tsx
      Approvals.tsx
      Connections.tsx
      FirstRun.tsx
    __tests__/
      no-direct-api-calls.test.ts   #禁止 fetch directa في الواجهة الأمامية
      spec-ui-and-journeys.test.tsx # i18n/RTL ورحلات المستخدم
    styles.css                 # رموز --nx-*، تخطيط منطقي فقط
```

### 5.3 `orchestrator/`

```
orchestrator/
  __init__.py
  manifest.py   # مخطط سجل المهام بخمسة حقول، التحقق، رفض الدورات، CONTRACT_PATH = docs/ORCHESTRATION.md
  engine.py     # OrchestrationEngine: DAG، موجات جاهزة متوازية، إعادة تخطيط، معبر
```

### 5.4 `integrations/`

```
integrations/
  browser_bridge/
    __init__.py
    protocol.py   # ثوابت البروتوكول، حالات الجسر، أوامر الوكيل، رموز الإغلاق، الاستجابات المحكمة
    service.py    # LocalBrowserBridge: الاقتران، آلة الحالة، قفل العلامة، إرسال أوامر وكيل
    adapters.py   # أدلة YAML، التحقق من المخطط، اختبار المنتقي، الإصلاح التلقائي، الاسترجاع
  userscript/
    nexus_bridge.user.js   # مستخدم Tampermonkey/Violentmonkey؛ WebSocket حلقي فقط
```

## 6. نموذج البيانات (النماذج المسلّمة)

جميع الجداول مؤرشحة على `organization_id` لعزل متعدد المستأجرين (multi-tenant). الهجر الأول `0001_initial_schema` ينشئ الجداول التالية:

| الجدول | الغرض |
|---|---|
| `organizations` | المؤسسات (مستوى استقلالية افتراضي = 3) |
| `users` | المستخدمون (كلمة مرور مجزأة بـ Argon2id) |
| `organization_members` | عضوية المؤسسة ودورها (`owner`،`admin`،`member`،`viewer`) |
| `auth_sessions` | جلسات المصادقة (رمز مجزأ، تاريخ انتهاء، إلغاء) |
| `credentials` | بيانات اعتماد مشفرة عند الراحة (مرجع `credential_ref` من型 `env:VAR_NAME` فقط) |
| `provider_connections` | اتصالات المزود (جلسة متصفح، محلي، API، MCP، CLI، مخصص) |
| `browser_devices` | أجهزة المتصفح المزدوجة (رمز مجزأ، إصدار المستخدم، حالة) |
| `browser_sessions` | جلسات علامات المتصفح (الملف الشخصي، معرف العلامة، المزود، الحالة) |
| `provider_adapters` | إصدارات أدلة مزودي الخدمة YAML (مؤرشف، قابل للاسترجاع) |
| `agents` | الوكلاء (الاسم، الهدف، وقت التشغيل، الاتصال، الأدوات، الحدود، مستوى الاستقلالية) |
| `agent_versions` | إصدارات وكيل غير قابلة للتغيير (لقطة التكوين) |
| `conversations` | المحادثات |
| `messages` | الرسائل (دور: user / assistant / tool) |
| `runs` | المهام (الحالة، نقطة تفتيش JSON، المخرج، رسالة الخطأ) |
| `events` | أحداث موقتة (event_id، sequence، event_type، payload) |
| `event_outbox` | مخرج الأحداث للنشر الموثوق |
| `approvals` | موافقات الأدوات (pending / approved / rejected) |
| `action_policies` | سياسات الاستقلالية لكل درجة |
| `audit_logs` | سجل التدقيق (الفاعل، الإجراء، القرار، التفاصيل المُحذوفة) |
| `missions` / `mission_tasks` | المهام متعددة العاملين وتقاريرها |
| `system_states` | حالات نظامية (مثل الإيقاف الطارئ، قواعد السياسة) |

## 7. التدقيق والمصادقة والصلاحيات (Q5)

- كل نقطة نهاية غير عامة تتطلب جلسة صالحة (`nexus_session` HttpOnly أو `Authorization: Bearer <token>`).
- الطلبات غير المصادق عليها تُجاب بـ `401 Unauthorized`؛ دور غير مسموح يُجاب بـ `403 Forbidden`.
- تفويض الأدوار عبر `require_roles(...)` في `deps.py`؛ `X-Organization-Id` مزيف يُرفض بـ `403`.
- بيانات اعتماد API تُمرَّر فقط كمقارنة `env:VAR_NAME` (دالة `validate_credential_ref`)، وتُشفَّر عند الراحة بـ Fernet، وتُحذف في الأحداث والواجهة.

## 8. بوابة الأدوات (Tool Gateway) — SPEC §4.6

كل استدعاء أداة يمر عبر `ToolGateway`:

- الأدوات المدمجة المسجلة: `calculator` (حساب آمن عبر AST)، `current_time`، `http_get` (ضد مضيفين مسموح بهم فقط؛ افتراضيًا `example.com`،`api.github.com`)، `knowledge_search` (مُرجِع صريح `"not configured"` finché تُ 구성 — SPEC §3.3)، `workspace_note` (يتطلب موافقة approval، `leaves_sandbox=True`).
- التحقق من مخطط JSON لكل استدعاء.
- قائمة السماح لكل وكيل (`agent.tools_json`).
- تقييم سياسة الاستقلالية (درجات 0–3): الدرجة 0 تسأل قبل كل استدعاء؛ الدرجة 1 تسأل على الأدوات المحتاجة لموافقة؛ الدرجة 2 تسأل على الإجراءات الخارجية المحتاجة لموافقة؛ الدرجة 3 تسمح داخل العزل افتراضيًا.
- سجل تدقيق (`AuditLog`) لكل قرار، مع شطب الأسرار.

## 9. الأحداث وإعادة التشغيل (SPEC §4.7 / §7)

- envelope حدث موحد: `event_id`،`event_version`،`organization_id`،`run_id`،`task_id`،`agent_id`،`correlation_id`،`sequence`،`event_type`،`timestamp`،`source_runtime`،`payload`.
- `sequence` متزايد لكل مهمة؛ `/api/runs/{id}/events` و `/ws/runs/{id}?after_sequence=N` يدعمان إعادة التشغيل بالتسلسل.
- النشر/الاشتراك عبر `EventBus` داخل العملية لبث مباشر لواجهات الويب.

## 10. الإيقاف الطارئ (Global Emergency Stop)

- حالة عالمية محفوظة في `system_states` under key `emergency_stop`.
- `GET /api/system/emergency-stop` يقرأ الحالة؛ `POST` يُفعِّل (يُلغي المهام النشطة/المتوقفة في المؤسسة ويصدر أحداث `emergency_stop.engaged`،`run.cancelled`); `POST /.../clear` يُلغي (مقتصر على `owner`،`admin`).
- وقت التشغيل يتحقق من الحالة قبل كل خطوة ويُلغي المهمة إذا كان الإيقاف مفعلًا (خطأ `423 Locked`).

## 11. مصفوفة القدرات الصادقة لكل نوع اتصال (SPEC §3.3)

| نوع الاتصال | الدفق | استدعاء الأداة الأصلي | الإخراج المهيكَل | الوسائط المتعددة | الإبلاغ عن الاستخدام | وضع الوكيل | التزامن الأقصى |
|---|---|---|---|---|---|---|---|
| `browser_session` | supported | unsupported | partial | not_verified | unsupported | supported | 1 |
| `local` (Ollama) | supported | supported | supported | unsupported | supported | unsupported | 4 |
| `api` (OpenAI-compatible، معطل افتراضيًا) | supported | supported | supported | partial | supported | unsupported | 8 |

جلسة المتصفح تُبلِّغ `usage: null` دائمًا. القدرات تُبلَّغ بـ `supported`،`partial`،`unsupported`،`not_verified` — لا تُبتكر قدرات.

## 12. توافق العقود

- **`docs/API.md`:** كل مسار في الجدول الآلي مُنفَّذ في `backend/app/api/routes_*.py` ويُعكس في `frontend/src/api/apiClient.ts` (`API_ENDPOINTS`). اختبار `client-contract.test.ts` يفشل إذا انحرف أي جانب.
- **`docs/ORCHESTRATION.md`:**唯一 سجل المهام؛ `orchestrator/manifest.py.CONTRACT_PATH` يشير إليه بالضبط.
- **`docs/ACCEPTANCE.md\):** هذه الوثيقة تصف نفس القطع المسلّمة التي تُسجِّل ACCEPTANCE.md case بأنها مكتملة/جزءًا مكتمل/مؤجلة، ولا تضيف ادعاءات خارجها.

لا تحتوي هذه الوثيقة على أسرار أو قيم مباشرة حية، ولا تُدَّعي أي ميزة غير مُسلَّمة.
