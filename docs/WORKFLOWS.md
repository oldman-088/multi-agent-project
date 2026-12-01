# محرك المهام (Workflow Engine) — `apps/backend/app/workflows/`

> شريحة مستقلة داخل مستودع AATM: **مكتبة** محرك المهام (task DAG + مطالبات ذرّية +
> جدولة محدودة)، لا تطبيق FastAPI ثانٍ ولا قاعدة بيانات ثانية. تُنفَّذ داخل
> عملية العامل (`backend/app/`) أو داخل أي عملية أخرى تستوردها.

المرجع: `docs/SPEC.md` §10 (تخطيط المستودع) و§6 Phase 3 (محرك القوة العاملة)
و§14.4 (ميزانية إعادة التخطيط). هذه الشريحة هي استكمال العمل الموجود في
طلب السحب #6، على المسار الذي يحدّده `docs/SPEC.md` §10.

---

## 1. ما الذي تقدّمه الشريحة

| الحاجة (SPEC) | التنفيذ | الملف |
|---|---|---|
| «يحلّل المهمة إلى DAG ويتأكد من عدم وجود دورات» | `validate_dag` (+ `find_cycle`, `ready_tasks`) | `app/workflows/dag.py` |
| «يطالب المهام ذرّيًا» | `claim_task` + `complete_claim` + `release_claim` + `start_claim` | `app/workflows/claims.py` |
| «يشغّل المهام المستقلة بالتوازي ضمن الحدود» | `run_workflow` | `app/workflows/scheduler.py` |
| «يعيد محاولة المهام الفاشلة» | `RetryPolicy` (تراجع أُسّي) | `app/workflows/limits.py` |
| «يعيد التخطيط عند الفشل المتكرر» | `replan=` + **ميزانية إعادة التخطيط** | `app/workflows/scheduler.py` |
| «حدود صلبة على العمال والتوازي والوقت والخطوات» | `HardLimits` + أسقف مطلقة ثابتة | `app/workflows/limits.py` |
| «يوزّع العمال حسب الدور والقدرة» | `WorkerSpec` + مطابقة الأدوار/القدرات | `app/workflows/workers.py` |
| «ينبّه إذا كانت مهمة واجهة ومهمة خادم بلا عقد مشترك» | `contract_warnings` | `app/workflows/contracts.py` |
| «قوائم دارات» | `CircuitBreaker` (مغلقة/مفتوحة/نصف مفتوحة) | `app/workflows/circuit.py` |
| «يجمع النتائج» | `RunReport` | `app/workflows/scheduler.py` |

## 2. الاستخدام

```python
from app.workflows import (
    HardLimits, RetryPolicy, TaskSpec, WorkerSpec, run_workflow, validate_dag,
)

plan = [
    TaskSpec(task_id="api", kind="backend", required_capabilities=("python",)),
    TaskSpec(task_id="ui", kind="frontend", depends_on=("api",),
             contract_group="chat", contract="chat-v1"),
]
validate_dag(plan)  # يرفع DAGCycleError عند وجود دورة

report = run_workflow(
    plan,
    execute=my_executor,                       # Callable[[TaskSpec], Any]
    limits=HardLimits(max_workers=4, max_tasks=32, max_seconds=300, max_steps=256),
    retry=RetryPolicy(max_attempts=3, backoff_seconds=1.0, backoff_multiplier=2.0),
    workers=[WorkerSpec(worker_id="w-1", roles=("backend",), capabilities=("python",))],
)
report.status          # RunStatus.COMPLETED | FAILED | TIMED_OUT | STEP_LIMIT_REACHED
report.outcome("api")  # TaskOutcome
report.parked          # {task_id: reason} — المهام الموقوفة عند نفاد الميزانية
report.warnings        # تحذيرات العقد المشترك
```

`apps/backend` هو جذر الاستيراد للشريحة (`app.workflows`). من جذر المستودع
يعمل الاستيراد عبر `pythonpath` في `pytest.ini`، ومن داخل الشريحة عبر
`pyproject.toml` الخاص بها.

## 3. الحدود الصلب

كل حدّ له **سقف مطلق ثابت** في `app/workflows/limits.py`؛ يمكن(configuration)
تخفيض الحدّ فقط ولا يمكن رفعه فوق السقف (وإلا رُفع `LimitExceededError`).

| الحدّ | الافتراضي | السقف المطلق | أين يُطبَّق |
|---|---|---|---|
| `max_workers` | 4 | 32 | حجم قائمة العمال + `ThreadPoolExecutor` |
| `max_concurrency` | `max_workers` | 32 | عدد المحاولات المتزامنة |
| `max_tasks` | 64 | 1024 | حجم الخطة + إضافات إعادة التخطيط |
| `max_seconds` | 300 | 3600 | موعد انتهاء الجدولة (المحاولات الجارية تُستنزف) |
| `max_steps` | 256 | 10000 | كل محاولة مُرسَلة وكل إعادة تخطيط تستهلك خطوة |
| `max_replans` | 4 | 64 | ميزانية إعادة التخطيط |
| `RetryPolicy.max_attempts` | 3 | 16 | محاولات المهمة الواحدة |

## 4. إعادة التخطيط والحدود (SPEC §14.4)

When a task exhausts its attempts it is **permanently failed**. The engine then
calls the `replan` callback, which may return replacement tasks; the dependents
of the failed task are rewired onto the replacements.

حدود إعادة التخطيط مطبَّقة بالكامل:

- **ميزانية إعادة التخطيط** (`max_replans`): عند نفادها تُوقَف المهمة
  (`parked`) ويستمر التشغيل ببقية المهام وتُدرَج في `report.parked`.
- **حدّ المهام**: خطة تتجاوز `max_tasks` تُرفض (والمهمة تُوقَف بدل تنفيذها).
- **حدّ الخطوات**: إعادة تخطيط لا تتّسع لها ميزانية الخطوات تُرفض.
- **سلامة الخطة**: استبدال بمعرّف مكرّر، أو يعتمد على المهمة الفاشلة، أو ينتج
  DAG غير صالح ⇒ تُرفض إعادة التخطيط ولا تُمسّ حالة التشغيل الجارية.

سلوك «الحدود» مقصود: **خطأ في الاستراتيجية لا يوقف المهمة** (SPEC §14.4: «لا
توقف المهمة»). لذلك تُقيَّد إعادة التخطيط الخاطئة وتُوقَف المهمة مع تسجيل السبب
في `report.parked` بدل رفع استثناء يوقف التشغيل كله.

## 5. توزيع العمال حسب الدور والقدرة

- **الأدوار** بدائل: يكفي أن يملك العامل أحد الأدوار المطلوبة.
- **القدرات** تراكمية: يجب أن يملك العامل كل القدرات المطلوبة.
- مهمة لا يملك أي عامل في القائمة صفتها ⇒ تُلغى بذكر السبب (ولا يُنفَّذ خطأً
  على عامل غير مناسب)، وتستمر بقية المهام.
- `WorkerSpec.max_attempts` ميزانية خاصة بكل عامل (عدد المحاولات التي ينفّذها
  في التشغيل الواحد).

## 6. المطالبات الذرّية والمتجدّدة

المطالبة (`claim_task`) عبارة عن `UPDATE` شرطي واحد
(`status = 'pending' AND attempts < max_attempts`) يُنفَّذ ذرّيًا على SQLite
وPostgreSQL معًا، ويختم مهمة العمل برمز عشوائي (`claim_token`) لا يملكه إلا
صاحب المطالبة، فتصبح الإكمال المزدوج مستحيلًا. آلة الحالة:

```
pending --claim_task--> claimed --start_claim--> running
    ^                        |                       |
    |                        |  release_claim       | complete_claim
    +------------------------+-----------------------+--> succeeded / failed
                                (إعادة محاولة)           (نهائي)
```

الجدول الدائم `workflow_tasks` مُعرَّف في `app/workflows/models.py` وله سلسلة
ترحيلات خاصة به في `apps/backend/migrations/` (جدول إصدارات مستقل:
`workflows_alembic_version`). **سلسلة ترحيلات المنصة في `backend/alembic/` لم
تُمسّ**، وكذلك عقود API المملوكة للعامل 1.

## 7. تحذير العقد المشترك

`contract_warnings` يقارن مهام الواجهة ومهام الخادم داخل `contract_group` واحد:

- `missing_contract`: مهمة لم تسمِّ عقدًا مشتركًا.
- `mismatched_contract`: الواجهة والخادم سمّيا عقدين مختلفين.

التحذير لا يوقف التشغيل؛ يسافر مع `report.warnings`.

## 8. التشغيل والاختبار

```bash
# الشريحة كاملة (من جذر المستودع)
python -m pytest apps/backend/tests -q

# البوابة الكاملة للمشروع (تشمل الشريحة)
bash scripts/check.sh

# بوابة التنسيق وحدها (مهمة CI المسمّاة run_qa_checks)
python -m backend.app.orchestrator --scope orchestrator
```

بوابة الجودة تغطي الشريحة: `ruff` و`ruff format --check` و`mypy --strict` و
`pytest` (انظر `scripts/check.sh` و`backend/app/orchestrator/qa.py`).

اختبار ترحيلات الشريحة (`apps/backend/tests/test_migrations.py`) ينفّذ دورة
`upgrade head → downgrade -1 → upgrade head` على SQLite، وعلى PostgreSQL 16
عند ضبط `NEXUS_TEST_POSTGRES_URL` (وإلا تخطّى الاختبار مع سبب صريح).

## 9. حدود هذا الشريحة

- الشريحة **مكتبة**: لا مسارات HTTP ولا مخطّط FastAPI جديد؛ ربطها بواجهة
  المنصة (مسارات العامل 1) عمل لاحق.
- مدير AATM (وهو منفّذ موازٍ) هو من يقسّم المهمة ويطلب توضيح الغموض ويطلب
  موافقة المالك على الخطة؛ المحرك يستقبل خطة معتمدة وينفّذها.
- لا يوجد ربط بعد بين محرك المهام ومحرّك الجدولة الأعلى في
  `backend/app/orchestrator/` أو `orchestrator/`؛ التكامل منفذ لاحق بمهمة
  مستقلة.
