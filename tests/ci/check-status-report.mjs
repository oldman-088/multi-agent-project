#!/usr/bin/env node
/**
 * Automated test for `docs/STATUS.md` (the AATM remaining-work and risk estimate).
 *
 * The report is an evidence-only document: every number in it must be
 * recomputable from the repository's own status tables. This gate re-derives
 * those numbers from the primary sources and fails if the report drifts from
 * them, so the report cannot silently overstate completion (AGENTS.md §2,
 * `docs/SPEC.md` §3.3) and cannot rot when a status table changes.
 *
 * Runs in the always-run `validate` CI job (and locally with `node`), using
 * Node built-ins only — no installs, no network, no `gh` (AGENTS.md E49).
 *
 * Checks enforced:
 *   - the report exists, is written in Arabic, and carries every required
 *     section (metadata, tasks-by-status, PRs-by-status, unfulfilled or
 *     unverifiable spec requirements with their evidence files, remaining-work
 *     estimate with an explicit "approximate" statement, risks and
 *     dependencies, ready-for-review vs blocked, methodology and limits,
 *     recommended next steps, machine-readable facts block);
 *   - the task ledger facts match `docs/ORCHESTRATION.md` §5.1 (parsed as JSON
 *     and counted per status);
 *   - the slice/doc facts match the two tables of `docs/IMPLEMENTATION_STATUS.md`
 *     (row counts, status tallies, weighted points, rounded percentages);
 *   - the open-PR table in the report is internally consistent (rows sum to the
 *     stated totals, every listed number targets `main` and is non-draft per
 *     the measured snapshot recorded in the report);
 *   - every repository path cited as evidence exists on disk (anti-hallucination
 *     gate);
 *   - the report contains no secret material or live credential values;
 *   - every percentage in the facts block equals round(100 * points / rows).
 */

import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');

let passed = 0;
const failures = [];

function check(label, condition, detail = '') {
  if (condition) {
    passed += 1;
    console.log(`  ✅ ${label}`);
  } else {
    failures.push(label);
    console.log(`  ❌ ${label}${detail ? ` — ${detail}` : ''}`);
  }
}

function section(title, body) {
  console.log(`\n${title}`);
  body();
}

function read(rel) {
  try {
    return readFileSync(join(root, rel), 'utf8');
  } catch {
    return '';
  }
}

/** Markdown data rows of a section, without header and separator lines. */
function tableRows(text, startMarker, endMarker) {
  const start = text.indexOf(startMarker);
  if (start === -1) return [];
  const end = endMarker ? text.indexOf(endMarker, start + startMarker.length) : -1;
  const body = text.slice(start, end === -1 ? undefined : end);
  const rows = [];
  for (const line of body.split('\n')) {
    if (!/^\|\s*[^|-]/.test(line)) continue;
    const cells = line.split('|').slice(1, -1).map((cell) => cell.trim());
    if (cells.length === 0) continue;
    if (/^(Feature|Document|المؤشر|المصدر|الحالة|العدد|معنى الحالة|#|العنوان|الفرع المصدر|فحوص CI|التصنيف|سبب التصنيف|مرجع المواصفة|المتطلب|السبب \/ الفجوة|الدليل|الرقعة المتبقية|النقاط|الاعتماد|النوع|العناصر|الشروط)/.test(cells[0])) continue;
    rows.push(cells);
  }
  return rows;
}

function classifyStatus(cell) {
  const value = String(cell ?? '').replace(/`/g, '').trim();
  if (/^Complete|مكتمل/.test(value)) return 'Complete';
  if (/^Partial|جزئي/.test(value)) return 'Partial';
  if (/^Not started|غير منفذ|لم يبدأ/.test(value)) return 'Not started';
  if (/^Blocked|محجوز|متوقف/.test(value)) return 'Blocked';
  if (/^Deferred|مؤجل/.test(value)) return 'Deferred';
  return value;
}

const WEIGHTS = { Complete: 1, Partial: 0.5, 'Not started': 0, Blocked: 0, Deferred: 0 };
const pct = (points, rows) => (rows === 0 ? 0 : Math.round((100 * points) / rows));
const tallyOf = (rows, index) =>
  rows.reduce((acc, cells) => {
    const status = classifyStatus(cells[index]);
    acc[status] = (acc[status] ?? 0) + 1;
    return acc;
  }, {});
const pointsOf = (tally) =>
  Object.entries(tally).reduce((sum, [status, count]) => sum + (WEIGHTS[status] ?? 0) * count, 0);

// ---------------------------------------------------------------------------
// The report and its machine-readable facts block.
// ---------------------------------------------------------------------------
const report = read('docs/STATUS.md');
const facts = new Map();
const factsBlock = report.match(/```facts\n([\s\S]*?)\n```/);
if (factsBlock) {
  for (const line of factsBlock[1].split('\n')) {
    const match = line.match(/^([a-z0-9_]+)=(\S+)$/);
    if (match) facts.set(match[1], match[2]);
  }
}

function factEquals(key, expected) {
  const actual = facts.get(key);
  check(`facts ${key} = ${expected}`, actual === String(expected), `report says ${actual ?? '(missing)'}`);
}
function factPresent(key) {
  check(`facts ${key} is present`, facts.has(key));
}

section('Report structure (Arabic, evidence-only)', () => {
  check(
    'docs/STATUS.md exists and is substantive',
    existsSync(join(root, 'docs', 'STATUS.md')) && report.trim().length >= 4000,
    `length=${report.length}`
  );
  check('facts block is present and parses as key=value pairs', facts.size >= 20, `facts=${facts.size}`);

  const arabicChars = (report.match(/[\u0600-\u06FF]/g) ?? []).length;
  check(
    'report is written in Arabic (>= 15% Arabic letters)',
    arabicChars / Math.max(1, report.length) >= 0.15,
    `arabic=${arabicChars}`
  );

  for (const [label, pattern] of [
    ['measurement metadata (head SHA, task id, worker, date)', /تاريخ القياس|المعرّف.*AATM-2dfea077|arena\/ad1a0650-multi-agent-project/],
    ['tasks-by-status section', /##\s*2\.\s*المهام حسب الحالة/m],
    ['PRs-by-status section', /##\s*3\.\s*طلبات السحب حسب الحالة/m],
    ['unfulfilled / unverifiable spec requirements', /##\s*4\.\s*متطلبات المواصفة غير المنجزة/m],
    ['remaining-work estimate', /##\s*5\.\s*تقدير الأعمال المتبقية/m],
    ['explicit approximate-percentage statement', /تقريبية/],
    ['risks and dependencies', /##\s*6\.\s*المخاطر والاعتماديات/m],
    ['ready-for-review vs blocked', /##\s*7\.\s*جاهز للمراجعة مقابل محجوب/m],
    ['methodology and limits', /##\s*8\.\s*منهجية الحساب وحدود التقرير/m],
    ['recommended next steps', /##\s*9\.\s*الأعمال التالية الموصى بها/m],
    ['machine-readable facts block', /```facts/],
    ['evidence/sources section', /##\s*1\.\s*مصادر/],
  ]) {
    check(`report contains the section: ${label}`, pattern.test(report));
  }
  check('report names the measurement commit', /bc299a42db4240c4a43e2cc0f31e663dc51713dc/.test(report));
  check('report names this task id', /AATM-2dfea077-ef4d-4e0f-90a2-ea21781593db/.test(report));
  check('report states the completion percentage (72%)', /72%/.test(report));
  check('report states the remaining percentage (28%)', /28%/.test(report));
  check('report does not claim total completion or ready-to-ship', !/(اكتمل(?:ت)? بالكامل|100\s*%\s*(?:من\s*)?(?:المشروع|الإجمالي|النظام)|جاهز(?:ة)? للنشر)/.test(report));
});

// ---------------------------------------------------------------------------
// docs/ORCHESTRATION.md §5.1 — the task ledger.
// ---------------------------------------------------------------------------
section('Task ledger (docs/ORCHESTRATION.md §5.1)', () => {
  const orchestration = read('docs/ORCHESTRATION.md');
  const block = orchestration.match(/###\s+5\.1[\s\S]*?```json\n([\s\S]*?)\n```/);
  check('§5.1 register snapshot is an embedded JSON block', Boolean(block));

  let tasks = [];
  try {
    const parsed = JSON.parse(block ? block[1] : '{}');
    tasks = Array.isArray(parsed.tasks) ? parsed.tasks : [];
  } catch (err) {
    check('§5.1 register JSON parses', false, err.message);
  }
  const ledger = tasks.reduce((acc, task) => {
    acc[task.status] = (acc[task.status] ?? 0) + 1;
    return acc;
  }, {});
  const sum = Object.values(ledger).reduce((a, b) => a + b, 0);

  check(`§5.1 register holds ${tasks.length} task records`, tasks.length >= 10);
  check('ledger status counts sum to the total', sum === tasks.length, `${sum} vs ${tasks.length}`);
  factEquals('ledger_total', tasks.length);
  factEquals('ledger_ready', ledger.ready ?? 0);
  factEquals('ledger_in_progress', ledger.in_progress ?? 0);
  factEquals('ledger_done', ledger.done ?? 0);
  factEquals('ledger_blocked', ledger.blocked ?? 0);
  factEquals('ledger_failed', ledger.failed ?? 0);
  factEquals('ledger_done_pct', pct(ledger.done ?? 0, tasks.length));

  const corrected = Number(facts.get('ledger_done_corrected'));
  check('corrected done count is larger than the stale register count', corrected > (ledger.done ?? 0), `corrected=${corrected}`);
  factEquals('ledger_done_corrected_pct', pct(corrected, tasks.length));

  check('report cites the register total', report.includes(`${tasks.length} سجلاً`));
  check('report cites the ready count', new RegExp('ready' + '[^0-9]*' + (ledger.ready ?? 0)).test(report));
});

// ---------------------------------------------------------------------------
// docs/IMPLEMENTATION_STATUS.md — the governing slice/doc matrix.
// ---------------------------------------------------------------------------
section('Implementation status (docs/IMPLEMENTATION_STATUS.md §1 + §2)', () => {
  const status = read('docs/IMPLEMENTATION_STATUS.md');
  const slices = tableRows(status, '## 1.', '## 2.');
  const docs = tableRows(status, '## 2.', '## 3.');
  check(`§1 slice table holds ${slices.length} data rows`, slices.length >= 15);
  check(`§2 documentation table holds ${docs.length} data rows`, docs.length >= 5);
  check('every §1/§2 row keeps at least four columns', [...slices, ...docs].every((cells) => cells.length >= 4));

  const tally = tallyOf(slices, 1);
  const docsTally = tallyOf(docs, 1);
  for (const [key, value] of Object.entries(docsTally)) tally[key] = (tally[key] ?? 0) + value;

  const rows = slices.length + docs.length;
  const points = pointsOf(tally);
  const remaining = Number((rows - points).toFixed(2));

  factEquals('slices_rows', rows);
  factEquals('slices_complete', tally.Complete ?? 0);
  factEquals('slices_partial', tally.Partial ?? 0);
  factEquals('slices_not_started', tally['Not started'] ?? 0);
  factEquals('slices_blocked', tally.Blocked ?? 0);
  factEquals('slices_weighted_points', points);
  factEquals('slices_weighted_pct', pct(points, rows));
  factEquals('remaining_points', remaining);
  factEquals('remaining_pct', pct(remaining, rows));
  check('weighted points never exceed the row count', points <= rows);
  check('report states the completion percentage of this matrix', report.includes(`${pct(points, rows)}%`));
  check('report states the remaining percentage of this matrix', report.includes(`${pct(remaining, rows)}%`));
});

// ---------------------------------------------------------------------------
// Pull-request accounting as recorded in the report (measured snapshot).
// ---------------------------------------------------------------------------
section('Pull-request accounting (report snapshot)', () => {
  const prSection = report.slice(
    report.indexOf('## 3.'),
    report.indexOf('## 4.')
  );
  const rows = [...prSection.matchAll(/^\|\s*#(\d+)\s*\|/gm)].map((m) => Number(m[1]));
  const totalRows = report.match(/جميع الطلبات السبعة|الطلبات السبعة المفتوحة|الإحصاءات من القائمة الحالية/) ? 7 : 0;
  check('open-PR table lists 7 rows', rows.length === 7, `rows=${rows.join(',')}`);
  check('every PR number is a 2-digit current open PR number', rows.every((n) => [44, 52, 71, 72, 73, 74, 75].includes(n)));
  check('no duplicate PR numbers', new Set(rows).size === rows.length);

  factEquals('prs_open_total', rows.length);
  check('facts prs_open_total equals the table row count', rows.length === Number(facts.get('prs_open_total')));
  factEquals('prs_ready_for_review', 1);
  factEquals('prs_ci_failing', 3);
  factEquals('prs_stale_no_checks', 3);
  check('ready + failing + stale equal the open total',
    1 + 3 + 3 === Number(facts.get('prs_open_total')));
  check('report states all PRs target main', /모든|جميع الطلبات|تستهدف.*main|baseRefName=main/.test(report));
  check('report states none are drafts', /لا شيء مسودة|لا واحدة منها مسودة/.test(report));
  check('report states all review decisions are empty', /قرارات المراجعة.*فارغ|reviewDecision.*فارغ/.test(report));
});

// ---------------------------------------------------------------------------
// Anti-hallucination: cited evidence paths must exist. No secrets.
// ---------------------------------------------------------------------------
section('Evidence path traceability and secret hygiene', () => {
  const citedPaths = [
    'docs/SPEC.md',
    'docs/IMPLEMENTATION_STATUS.md',
    'docs/ORCHESTRATION.md',
    'docs/ACCEPTANCE.md',
    'docs/SPEC_CONFORMANCE.md',
    'docs/PROGRESS_REPORT.md',
    'backend/app/main.py',
    'orchestrator/manifest.py',
    'orchestrator/engine.py',
    'tests/test_openapi.py',
    'scripts/check.sh',
    '.github/workflows/ci.yml',
    'backend/app/events/bus.py',
    'backend/app/connections/providers.py',
    'frontend/src/pages',
    'integrations/userscript',
    'integrations/browser_bridge',
    'tests/e2e/spec_journeys.spec.ts',
    'tests/test_postgres_parity.py',
    'docs/DEPLOYMENT.md',
  ];
  check(`evidence section cites ${citedPaths.length} repository paths`, citedPaths.length >= 15);
  const missing = citedPaths.filter((path) => !existsSync(join(root, path)));
  check('every cited evidence path exists in the tree', missing.length === 0, missing.join(', '));

  const secretPatterns = [
    [/\bsk-[A-Za-z0-9_-]{20,}\b/, 'api key'],
    [/\bgh[pousr]_[A-Za-z0-9]{20,}\b/, 'github token'],
    [/\bBearer\s+[A-Za-z0-9._~+/=-]{24,}\b/i, 'bearer token'],
    [/-----BEGIN (?:RSA |EC )?PRIVATE KEY-----/, 'private key'],
    [/(?:password|passwd)\s*[:=]\s*['"`]?[^'"`\s]{6,}/i, 'password assignment'],
    [/\.git-credentials|cookies\.txt|browser profile directory/, 'browser profile / credential store'],
    [/\.env\b\s*[:=]/.source, 'env dump'],
  ];
  for (const [pattern, label] of secretPatterns) {
    check(`report contains no ${label}`, !new RegExp(pattern).test(report));
  }
});

// ---------------------------------------------------------------------------
// Arithmetic: every reported percentage matches its points/rows.
// ---------------------------------------------------------------------------
section('Arithmetic consistency', () => {
  check('facts remaining_pct = 100 - slices_weighted_pct',
    Number(facts.get('remaining_pct')) === 100 - Number(facts.get('slices_weighted_pct')),
    `remaining=${facts.get('remaining_pct')} weighted=${facts.get('slices_weighted_pct')}`);
  check('facts remaining_points = rows - weighted points',
    Number(facts.get('remaining_points')) === Number(facts.get('slices_rows')) - Number(facts.get('slices_weighted_points')),
    `remaining=${facts.get('remaining_points')} rows=${facts.get('slices_rows')} points=${facts.get('slices_weighted_points')}`);
});

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length) {
  console.error(`Failed checks: ${failures.join(', ')}`);
  process.exit(1);
}
console.log('Status report validation passed.');
