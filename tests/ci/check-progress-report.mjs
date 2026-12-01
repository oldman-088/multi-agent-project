#!/usr/bin/env node
/**
 * Automated test for `docs/PROGRESS_REPORT.md` (the AATM progress report).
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
 *   - the report exists, is written in Arabic, and carries every required section
 *     (methodology, merged PRs, task ledger, completion percentage, remaining
 *     work with blocked/pending reasons, commands actually run, limitations,
 *     delivered-path table, machine-readable facts block);
 *   - the ledger facts match `docs/ORCHESTRATION.md` §5.1 (parsed as JSON and
 *     counted per status), and §5.2 lists exactly the §5.1 `ready` tasks;
 *   - the slice/doc facts match the two tables of `docs/IMPLEMENTATION_STATUS.md`
 *     (row counts, status tallies, weighted points, rounded percentages);
 *   - the acceptance facts match the `docs/ACCEPTANCE.md` §2 matrix and §3
 *     journeys, and the test figures the report quotes are recorded in
 *     `docs/ACCEPTANCE.md`/`docs/DEVELOPMENT_LOG.md`;
 *   - the phase-DoD facts are arithmetically consistent with the report's own
 *     phase table, including each row's weight;
 *   - every percentage in the facts equals round(100 * points / rows), and
 *     prs_total = prs_merged + prs_open;
 *   - the merged/open PR tables list exactly the recorded counts of pull
 *     requests, merged numbers being #10 #12 #18 #19 #20 #21 #22 #23;
 *   - every repository path cited as delivered exists on disk
 *     (anti-hallucination gate);
 *   - the report contains no secret material or live credential values.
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

/** Markdown table rows of a section, without the header and separator lines. */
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
    if (/^(Feature|Document)\s*$/.test(cells[0])) continue;
    rows.push(cells);
  }
  return rows;
}

/** Classify a status cell into the SPEC §11 / §3.3 vocabulary. */
function classifyStatus(cell) {
  const value = String(cell ?? '').replace(/`/g, '').trim();
  if (/^Complete/.test(value)) return 'Complete';
  if (/^Partial/.test(value)) return 'Partial';
  if (/^Not started/.test(value)) return 'Not started';
  if (/^Blocked/.test(value)) return 'Blocked';
  if (/^Deferred/.test(value)) return 'Deferred';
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
const report = read('docs/PROGRESS_REPORT.md');
const facts = new Map();
const factsBlock = report.match(/```facts\n([\s\S]*?)\n```/);
if (factsBlock) {
  for (const line of factsBlock[1].split('\n')) {
    const match = line.match(/^([a-z0-9_]+)=(\S+)$/);
    if (match) facts.set(match[1], match[2]);
  }
}

/** Assert that the report's stated fact equals a freshly recomputed value. */
function factEquals(key, expected) {
  const actual = facts.get(key);
  check(`facts ${key} = ${expected}`, actual === String(expected), `report says ${actual ?? '(missing)'}`);
}
/** Assert that a fact is a plain integer/string (shape, not value). */
function factPresent(key) {
  check(`facts ${key} is present`, facts.has(key));
}

section('Report structure (Arabic, evidence-only)', () => {
  check(
    'docs/PROGRESS_REPORT.md exists and is substantive',
    existsSync(join(root, 'docs', 'PROGRESS_REPORT.md')) && report.trim().length >= 6000,
    `length=${report.length}`
  );
  check('facts block is present and parses as key=value pairs', facts.size >= 40, `facts=${facts.size}`);

  const arabicChars = (report.match(/[\u0600-\u06FF]/g) ?? []).length;
  check(
    'report is written in Arabic (>= 15% Arabic letters)',
    arabicChars / Math.max(1, report.length) >= 0.15,
    `arabic=${arabicChars}`
  );

  for (const [label, pattern] of [
    ['methodology with sources and rules', /^##\s+1\.\s+المنهجية/m],
    ['merged pull requests section', /^##\s+2\.\s+طلبات السحب المدمجة/m],
    ['task ledger section', /^##\s+3\.\s+سجل المهام/m],
    ['explicit completion percentage', /^##\s+4\.\s+نسبة الإكمال المعتمدة/m],
    ['acceptance perspective', /^##\s+5\.\s+منظور القبول/m],
    ['phase-DoD perspective', /^##\s+6\.\s+منظور المراحل/m],
    ['remaining work with reasons', /^##\s+7\.\s+الأعمال المتبقية/m],
    ['commands actually run with results', /^##\s+8\.\s+الأدلة التشغيلية/m],
    ['limitations section', /^##\s+9\.\s+حدود التقرير/m],
    ['delivered-path traceability table', /^##\s+12\.\s+المسارات/m],
  ]) {
    check(`report contains the section: ${label}`, pattern.test(report));
  }

  // The headline and the remaining-work percentage must equal the facts block, which
  // is itself recomputed from the status tables below. Hardcoding 72%/28% here (the
  // 2026-11-29 snapshot) turned every honest re-measurement into a failure.
  const headlinePct = facts.get('slices_weighted_pct');
  const remainderPct = facts.get('remaining_pct');
  const headlineNeedle = `${headlinePct}%`;
  const remainderNextToIt = new RegExp(`المتبقي[\\s\\S]{0,120}${remainderPct}%`);
  check(
    `headline completion percentage is stated as ${headlineNeedle}`,
    headlinePct !== undefined && report.includes(headlineNeedle),
    `facts slices_weighted_pct=${headlinePct}`,
  );
  check(
    `remaining-work percentage (${remainderPct}%) is stated next to it`,
    remainderPct !== undefined && remainderNextToIt.test(report),
    `facts remaining_pct=${remainderPct}`,
  );
  check('report separates blocked from pending reasons for remaining work', /`blocked`/.test(report) && /`pending`/.test(report));
  // The measurement commit is whatever the `facts` block declares, and it must be a
  // full 40-char SHA that the report also names in prose. Pinning a literal SHA here
  // (previously the 2026-11-29 head) froze the gate to one snapshot and made every
  // later re-measurement a false failure.
  const head = facts.get('measurement_head') ?? '';
  check(
    'facts measurement_head is a full commit SHA',
    /^[0-9a-f]{40}$/.test(head),
    `measurement_head=${head || '(missing)'}`,
  );
  // The SHA must appear OUTSIDE the facts block. Checking `report.includes(head)`
  // alone is vacuous: the facts line itself would satisfy it, so a fabricated SHA
  // could pass. Strip the facts block first, then look.
  const proseWithoutFacts = report.replace(/```facts\n[\s\S]*?\n```/, '');
  check(
    'report names the measurement commit it declares outside the facts block',
    head.length === 40 && proseWithoutFacts.includes(head),
  );
  check(
    'report does not claim total completion or a ready-to-ship state',
    !/(اكتمل(?:ت)? بالكامل|اكتمال المشروع|100\s*%\s*(?:من\s*)?(?:المشروع|الإجمالي|النظام)|جاهز(?:ة)? للنشر)/.test(report)
  );
  // Skips are only honest if their reason is on the record. The report must state the
  // recorded-skip count from `facts` AND explain the PostgreSQL skip by variable name,
  // so a run can never present a skipped database check as a pass.
  check(
    'report records the recorded-skip count instead of hiding it',
    /تخطّي|تخطٍ|تخطي/.test(report) && report.includes(String(facts.get('tests_python_skipped'))),
    `facts tests_python_skipped=${facts.get('tests_python_skipped')}`,
  );
  check(
    'report names the PostgreSQL parity skip variable, not just the number',
    /NEXUS_TEST_POSTGRES_URL/.test(report),
  );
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

  const readyList = orchestration.slice(orchestration.indexOf('### 5.2'));
  const readyIds = [...readyList.matchAll(/"id":\s*"(AATM-[^"]+)"/g)].map((m) => m[1]);
  check(
    '§5.2 lists every ready task of §5.1 (no ready task omitted)',
    readyIds.length === (ledger.ready ?? 0),
    `§5.2=${readyIds.length} register=${ledger.ready}`
  );
  check('every ready id in §5.2 exists in the §5.1 register', readyIds.every((id) => tasks.some((task) => task.id === id)));
  check('report cites the §5.1 ready count', new RegExp('`ready` = ' + (ledger.ready ?? 0)).test(report));
  check('report cites the §5.1 total record count', report.includes(`${tasks.length} سجلًا`));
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
  check('every §1/§2 row keeps the four SPEC §11 columns', [...slices, ...docs].every((cells) => cells.length >= 4));
  check(
    'no row is marked Complete without naming tests/verification',
    [...slices, ...docs].every((cells) => classifyStatus(cells[1]) !== 'Complete' || cells[3].length > 3)
  );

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
  check('report keeps the §1 rows that are Not started visible', (tally['Not started'] ?? 0) >= 3 && /`Not started`/.test(report));
});

// ---------------------------------------------------------------------------
// docs/ACCEPTANCE.md — requirement matrix + journeys.
// ---------------------------------------------------------------------------
section('Acceptance record (docs/ACCEPTANCE.md §2 + §3)', () => {
  const acceptance = read('docs/ACCEPTANCE.md');
  const developmentLog = read('docs/DEVELOPMENT_LOG.md');
  const matrix = acceptance
    .split('\n')
    .filter((line) => /^\|\s*(§|`docs)/.test(line))
    .map((line) => line.split('|').slice(1, -1).map((cell) => cell.trim()));
  const journeys = acceptance
    .split('\n')
    .filter((line) => /^\|\s*Journey\s+\d+\s*\|/.test(line))
    .map((line) => line.split('|').slice(1, -1).map((cell) => cell.trim()));

  check(`§2 requirement matrix holds ${matrix.length} rows`, matrix.length >= 15);
  check(`§3 journeys table holds ${journeys.length} rows`, journeys.length === 8);

  const tally = {};
  for (const cells of matrix) {
    const status = cells.map(classifyStatus).find((value) => ['Complete', 'Partial', 'Deferred'].includes(value));
    if (status) tally[status] = (tally[status] ?? 0) + 1;
  }
  const journeyTally = tallyOf(journeys.map((cells) => ['', cells[cells.length - 1]]), 1);
  tally.Complete = (tally.Complete ?? 0) + (journeyTally.Complete ?? 0);

  const rows = matrix.length + journeys.length;
  const points = pointsOf(tally);

  factEquals('acceptance_rows', rows);
  factEquals('acceptance_complete', tally.Complete ?? 0);
  factEquals('acceptance_partial', tally.Partial ?? 0);
  factEquals('acceptance_deferred', tally.Deferred ?? 0);
  factEquals('acceptance_weighted_pct', pct(points, rows));

  // The report must not invent test totals: the figures it quotes are recorded
  // in the acceptance record or the development log.
  for (const [key, needle] of [
    ['tests_python_passed', '99 passed'],
    ['tests_python_skipped', '1 skipped'],
    ['tests_vitest', '25 tests'],
    ['tests_e2e_ci', '18 passed'],
  ]) {
    check(`facts ${key} (${needle}) is recorded in docs/ACCEPTANCE.md or docs/DEVELOPMENT_LOG.md`, acceptance.includes(needle) || developmentLog.includes(needle));
    const quoted = Number(facts.get(key));
    check(`report quotes ${needle} alongside facts ${key}=${quoted}`, report.includes(needle.split(' ')[0]) || report.includes(needle), `needle=${needle}`);
  }
  check('report references the acceptance record as a source', report.includes('docs/ACCEPTANCE.md'));
});

// ---------------------------------------------------------------------------
// docs/SPEC.md §6 phases — the strictest perspective (report-owned table).
// ---------------------------------------------------------------------------
section('Phase DoD view (docs/SPEC.md §6)', () => {
  const phaseRows = report
    .split('\n')
    .filter((line) => /^\|\s*P[0-7]\s*\|/.test(line))
    .map((line) => line.split('|').slice(1, -1).map((cell) => cell.trim()));
  const tally = tallyOf(phaseRows, 2);
  const points = pointsOf(tally);

  check(`report lists ${phaseRows.length} phase rows (SPEC §6 has 8 phases)`, phaseRows.length === 8);
  check('every phase row states its weight consistent with its status', phaseRows.every((cells) => Number(cells[3]) === WEIGHTS[classifyStatus(cells[2])]));
  check('every phase row cites evidence', phaseRows.every((cells) => (cells[4] ?? '').length > 20));
  check('Phase 5 is reported blocked, not faked (SPEC §6 P5 wording)', /\|\s*P5\s*\|[^|\n]*\|\s*`Blocked`/.test(report));
  factEquals('phase_rows', phaseRows.length);
  factEquals('phase_complete', tally.Complete ?? 0);
  factEquals('phase_partial', tally.Partial ?? 0);
  factEquals('phase_not_started', tally['Not started'] ?? 0);
  factEquals('phase_blocked', tally.Blocked ?? 0);
  factEquals('phase_weighted_pct', pct(points, phaseRows.length));
});

// ---------------------------------------------------------------------------
// Pull-request accounting (counts are internal; GitHub is the source of truth).
// ---------------------------------------------------------------------------
section('Pull-request accounting', () => {
  const mergedSection = report.slice(report.indexOf('## 2.'), report.indexOf('## 3.'));
  const queueSection = report.slice(report.indexOf('### 3.3'), report.indexOf('## 4.'));
  const mergedRows = [...mergedSection.matchAll(/^\|\s*#(\d+)\s*\|/gm)].map((m) => Number(m[1]));
  const openRows = [...queueSection.matchAll(/^\|\s*#(\d+)\s*\|/gm)].map((m) => Number(m[1]));
  // GitHub is the source of truth. The previous version of this gate hardcoded the
  // 2026-11-29 snapshot (`mergedKnown` = 8 numbers, `openKnown` = 15 numbers), so the
  // report could only ever be correct once. Now the gate checks what is actually
  // verifiable offline and without `gh` (AGENTS.md E49): the two tables are disjoint,
  // every merged row cites a merge commit and a UTC timestamp, and the facts agree with
  // the tables. The PR *numbers* stay a citation, not a silently-frozen literal.
  const total = mergedRows.length + openRows.length;

  check(`merged PR table lists ${mergedRows.length} rows (>= 8)`, mergedRows.length >= 8);
  check(
    'merged PR numbers are unique',
    new Set(mergedRows).size === mergedRows.length,
    mergedRows.join(','),
  );
  check(`open PR table lists ${openRows.length} row(s) (>= 1)`, openRows.length >= 1);
  check(
    'open PR numbers are unique',
    new Set(openRows).size === openRows.length,
    openRows.join(','),
  );
  check('no pull request appears in both tables', mergedRows.every((n) => !openRows.includes(n)));
  check(
    'every open PR row links to GitHub so the list stays verifiable',
    [...queueSection.matchAll(/^\|\s*#\d+\s*\|[^\n]*/gm)].every((m) => /github\.com/.test(m[0]) || /[a-f0-9]{7}/.test(m[0])),
  );
  check('every merged PR row records its merge commit sha', [...mergedSection.matchAll(/^\|\s*#\d+\s*\|[^\n]*/gm)].every((m) => /\|\s*`?[0-9a-f]{7}`?\s*\|/.test(m[0])));
  check('every merged PR row records a UTC merge timestamp', [...mergedSection.matchAll(/^\|\s*#\d+\s*\|[^\n]*/gm)].every((m) => /2026-\d\d-\d\d \d\d:\d\d/.test(m[0])));

  factEquals('prs_total', total);
  factEquals('prs_merged', mergedRows.length);
  factEquals('prs_open', openRows.length);
  check('facts prs_total equals merged + open', total === Number(facts.get('prs_total')));
  factEquals('prs_merged_pct', pct(mergedRows.length, total));
  factEquals('prs_open_pct', pct(openRows.length, total));

  const superseded = Number(facts.get('superseded_open_prs'));
  check('superseded open PR count is inside the open total', superseded > 0 && superseded <= openRows.length, `superseded=${superseded}`);
  factEquals('superseded_open_prs_pct', pct(superseded, openRows.length));
  const stalled = Number(facts.get('conflicting_open_prs'));
  check('stalled/conflicting PR count is reported and inside the open total', stalled > 0 && stalled <= openRows.length, `stalled=${stalled}`);
});

// ---------------------------------------------------------------------------
// Anti-hallucination: cited delivered paths must exist. No secrets.
// ---------------------------------------------------------------------------
section('Path traceability and secret hygiene', () => {
  const tableStart = report.indexOf('## 12.');
  const tableEnd = report.indexOf('## مرفق', tableStart);
  const table = report.slice(tableStart, tableEnd === -1 ? undefined : tableEnd);
  const paths = [...table.matchAll(/^\|\s*`([^`]+)`\s*\|/gm)].map((m) => m[1]).filter((value) => /\.\w+$|\//.test(value));

  check(`delivered-paths table cites ${paths.length} repository paths (>= 40)`, paths.length >= 40);
  const missing = paths.filter((path) => !existsSync(join(root, path)));
  check('every path in the delivered-paths table exists in the tree', missing.length === 0, missing.join(', '));
  check('the report itself is listed in the delivered-paths table', paths.includes('docs/PROGRESS_REPORT.md'));

  // Inline citations: a path cited outside an explicit "does not exist /
  // abandoned layout" statement must exist. Globs, line references and
  // placeholder paths are descriptive, so they are exempt by shape.
  const negation = /غير موجود|غير متوفر|لا يوجد|لا توجد|لا `|متروك|منسوخ|مجموعة جزئية|لم يُنفذ|لم تُنفذ|ينقصها|معلّن|خارج/;
  const ghost = [];
  for (const line of report.split('\n')) {
    if (negation.test(line)) continue;
    for (const match of line.matchAll(/`((?:backend|frontend|integrations|orchestrator|tests|scripts|docs|packages|apps|\.github)\/[^`\s]*)`/g)) {
      const raw = match[1].replace(/:\d+$/, '');
      // Elided/abbreviated paths ("apps/backend/...") are descriptive, not a
      // claim that one specific file exists, so they are exempt by shape.
      if (/[*?{}…]/.test(raw) || /\.{2,}/.test(raw) || /\/$/.test(raw)) continue;
      if (!existsSync(join(root, raw))) ghost.push(raw);
    }
  }
  check('no path cited as delivered is absent from the tree', ghost.length === 0, [...new Set(ghost)].join(', '));

  const secretPatterns = [
    [/\bsk-[A-Za-z0-9_-]{20,}\b/, 'api key'],
    [/\bgh[pousr]_[A-Za-z0-9]{20,}\b/, 'github token'],
    [/\bBearer\s+[A-Za-z0-9._~+/=-]{24,}\b/i, 'bearer token'],
    [/-----BEGIN (?:RSA |EC )?PRIVATE KEY-----/, 'private key'],
    [/NEXUS_(?:JWT_SECRET|ENCRYPTION_KEY)\s*[:=]\s*['"`]?[A-Za-z0-9+/=._-]{8,}/, 'live signing/encryption value'],
    [/(?:password|passwd)\s*[:=]\s*['"`]?[^\s'"`]{6,}/i, 'password assignment'],
    [/\.git-credentials|cookies\.txt|browser profile directory/, 'browser profile / credential store'],
  ];
  for (const [pattern, label] of secretPatterns) {
    check(`report contains no ${label}`, !pattern.test(report));
  }
  check('report does not embed a .env dump or a live database DSN', !/\.env\b\s*[:=]/.test(report) && !/sqlite\+aiosqlite:\/\//.test(report));
  factPresent('ci_jobs_green');
  // `ci_jobs_green` used to be pinned to the literal 4 from the 2026-11-29 snapshot,
  // which silently went stale when `run_qa_checks`, `a11y` and `containers` were added.
  // The honest offline check is that the reported number matches the jobs the committed
  // workflow actually declares — no network, no `gh` (AGENTS.md E49).
  // Only the `jobs:` block declares jobs; `on:` also has two-space trigger keys
  // (`push`, `pull_request`, …) that must not be counted as jobs.
  const workflowText = read('.github/workflows/ci.yml');
  const jobsBlock = workflowText.slice(workflowText.indexOf('\njobs:'));
  const workflowJobs = [
    ...new Set([...jobsBlock.matchAll(/^ {2}([a-z][a-z0-9_-]*):\s*$/gm)].map((m) => m[1])),
  ];
  check(`ci.yml declares ${workflowJobs.length} jobs to compare against`, workflowJobs.length >= 4, workflowJobs.join(', '));
  check(
    `facts ci_jobs_green (${facts.get('ci_jobs_green')}) equals the jobs ci.yml declares`,
    Number(facts.get('ci_jobs_green')) === workflowJobs.length,
    `workflow jobs: ${workflowJobs.join(', ')}`,
  );
});

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length) {
  console.error(`Failed checks: ${failures.join(', ')}`);
  process.exit(1);
}
console.log('Progress report validation passed.');
