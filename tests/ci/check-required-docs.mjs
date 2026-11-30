#!/usr/bin/env node
/**
 * Lightweight contract checks for the required documentation slice (SPEC §11).
 * Uses Node built-ins so the unconditional CI validation job needs no install.
 */
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const files = [
  'docs/INSTALL.md',
  'docs/DEVELOPMENT.md',
  'docs/DEVELOPMENT_LOG.md',
  'docs/IMPLEMENTATION_STATUS.md',
  'docs/UI_GUIDE.md',
  'docs/DEPLOYMENT.md',
  'docs/security/REVIEW.md',
  'docs/security/SECURITY.md',
];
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
function read(rel) {
  try {
    return readFileSync(join(root, rel), 'utf8');
  } catch {
    return '';
  }
}

console.log('Required documentation files');
const docs = new Map();
for (const path of files) {
  const content = read(path);
  docs.set(path, content);
  check(`${path} exists and is substantive`, existsSync(join(root, path)) && content.trim().length >= 700);
  check(`${path} contains a Markdown heading`, /^#\s+.+/m.test(content));
}

const install = docs.get('docs/INSTALL.md');
check('install guide covers prerequisites, setup, and health verification',
  /## 1\./.test(install) && /## 2\./.test(install) && /api\/health/.test(install));
check('install guide documents CI-backed quality commands',
  install.includes('scripts/check.sh') && install.includes('npm test'));

const development = docs.get('docs/DEVELOPMENT.md');
check('development guide documents all current CI jobs',
  ['validate', 'typecheck', 'check', 'e2e'].every((job) => development.includes(`\`${job}\``)));
check('development guide states relative API URLs and logical CSS rules',
  development.includes('/api/') && /خصائص CSS المنطقية/.test(development));

const log = docs.get('docs/DEVELOPMENT_LOG.md');
check('development log records environment, work, tests, issues, and next step',
  ['البيئة', 'العمل', 'الاختبارات', 'المشكلات', 'الخطوة التالية'].every((term) => log.includes(term)));

const status = docs.get('docs/IMPLEMENTATION_STATUS.md');
check('implementation status includes SPEC status vocabulary',
  ['Complete', 'Partial', 'Not started', 'Blocked'].every((statusName) => status.includes(statusName)));
check('implementation status tables include paths, tests, and notes columns',
  status.includes('Implementation path') && status.includes('Tests') && status.includes('Notes'));

const ui = docs.get('docs/UI_GUIDE.md');
// The guide must describe the delivered screenshot evidence AND stay honest
// about what it does not prove (§8 "أمور لم تُحسم").
check('UI guide covers tokens, RTL, screen routes, and screenshot limitations',
  ui.includes('--nx-') && /RTL/.test(ui) && /\/chat/.test(ui) &&
  /docs\/screenshots\/a11y\//.test(ui) && /أمور لم تُحسم/.test(ui));
check('UI guide documents how a screenshot baseline is refreshed deliberately',
  ui.includes('npm run screenshots') && ui.includes('UPDATE_SCREENSHOTS=1'));
check('UI guide names the committed baseline source of truth',
  ui.includes('tests/a11y/support/snapshots.ts') && ui.includes('check-a11y-snapshots.mjs'));

const deployment = docs.get('docs/DEPLOYMENT.md');
check('deployment guide distinguishes CI from deploy and records no compose setup',
  deployment.includes('workflow') && /ليس آلية نشر/.test(deployment) && /Docker\/Compose/.test(deployment));

const review = docs.get('docs/security/REVIEW.md');
check('security review records dated scope, findings, and a release decision',
  /2026-11-29/.test(review) && /SEC-0[1-9]/.test(review) && /غير معتمد/.test(review));
const security = docs.get('docs/security/SECURITY.md');
check('security policy covers threat boundaries and mandatory browser prohibitions',
  /نموذج التهديد/.test(security) && /loopback/.test(security) && /CAPTCHA/.test(security));

/* -------------------------------------------------------------------------- */
/* SPEC §11 — the documentation contract must describe the delivered tree.    */
/* -------------------------------------------------------------------------- */

const spec = read('docs/SPEC.md');
const sectionStart = spec.indexOf('## 11. REQUIRED DOCUMENTATION');
const sectionEnd = spec.indexOf('## 12.', sectionStart);
const specSection = sectionStart === -1 ? '' : spec.slice(sectionStart, sectionEnd);

check('docs/SPEC.md still declares a §11 documentation section', specSection.length > 0);
check(
  'SPEC §11 states the status of every required document (not just a wish list)',
  /\|\s*Document\s*\|\s*Status\s*\|/.test(specSection),
);
check(
  'SPEC §11 keeps the §3.3 status vocabulary',
  ['Complete', 'Partial', 'Not started'].every((word) => specSection.includes(word)),
);
check(
  'SPEC §11 documents the RTL/LTR screenshot evidence section',
  /###\s+11\.1\b/.test(specSection) && specSection.includes('docs/screenshots/a11y/'),
);

// Every data row of the §11 table: `| Document | Status | Content | Verified by |`.
// Only the table itself is parsed (up to the next heading), so the §11.1
// evidence table cannot leak into this inventory.
const specTable = specSection.slice(0, specSection.indexOf('\n### 11.1') + 1 || undefined);
// Cells are split on unescaped pipes only: a cell may document a Markdown table
// shape, which needs `\\|` inside it.
const splitRow = (line) =>
  line
    .replace(/\\\|/g, '\u0000')
    .split('|')
    .slice(1, -1)
    .map((cell) => cell.replace(/\u0000/g, '|').trim());

const specRows = specTable
  .split('\n')
  .filter((line) => /^\|\s*`?[A-Za-z]/.test(line) && !/^\|\s*Document\s*\|/.test(line))
  .map(splitRow);

check('SPEC §11 table has one row per required document', specRows.length >= 15, `${specRows.length} rows`);
check(
  'every §11 row carries four cells (document, status, content, verification)',
  specRows.every((cells) => cells.length === 4),
  specRows.filter((cells) => cells.length !== 4).map((cells) => cells[0]).join(', '),
);

const completeRows = specRows.filter((cells) => /^Complete\b/.test(cells[1]));
check('SPEC §11 marks the delivered documents Complete', completeRows.length >= 15, `${completeRows.length}`);
check(
  'every Complete §11 row names the automated verification that enforces it',
  completeRows.every((cells) => cells[3].length > 5 && /`[^`]+\.(?:mjs|py|tsx?|sh)`/.test(cells[3])),
  completeRows.filter((cells) => !/`[^`]+\.(?:mjs|py|tsx?|sh)`/.test(cells[3])).map((cells) => cells[0]).join(', '),
);

const notStartedRows = specRows.filter((cells) => /^Not started\b/.test(cells[1]));
check(
  'SPEC §11 keeps at least one honest Not started row (the OpenAPI artifact)',
  notStartedRows.length >= 1,
  notStartedRows.map((cells) => cells[0]).join(', '),
);
check(
  'the OpenAPI export is reported as Not started, not claimed as delivered',
  notStartedRows.some((cells) => /OpenAPI/i.test(cells[0])),
);

// Every document the §11 table names must exist: the table may not cite a doc
// that is not in the tree (and a doc that ships must be listed here).
const specDocPaths = [
  ...new Set(
    [
      ...specRows.map((cells) => cells[0].match(/`(docs\/[A-Za-z0-9_./-]+\.md)`/)?.[1]),
      ...specRows.map((cells) => cells[2]?.match(/`(docs\/[A-Za-z0-9_./-]+\.md)`/)?.[1]),
    ].filter(Boolean),
  ),
];
check(
  'SPEC §11 cites the document paths it governs',
  specDocPaths.length >= 15,
  `${specDocPaths.length} paths`,
);
const missingSpecDocs = specDocPaths.filter((path) => !existsSync(join(root, path)));
check(
  'every document SPEC §11 lists as delivered exists in the tree',
  missingSpecDocs.length === 0,
  `missing: ${missingSpecDocs.join(', ')}`,
);

// The verification a §11 row names must be a real file, so the claim "this is
// machine-enforced" cannot point at something that does not exist.
const verificationPaths = [
  ...new Set(
    completeRows
      .flatMap((cells) => [...cells[3].matchAll(/`([A-Za-z0-9_./-]+\.(?:mjs|py|tsx?|sh))`/g)])
      .map((match) => match[1]),
  ),
];
check(
  'SPEC §11 names the verification suites it relies on',
  verificationPaths.length >= 5,
  `${verificationPaths.length} suites`,
);
const ghostVerifications = verificationPaths.filter((path) => !existsSync(join(root, path)));
check(
  'every verification SPEC §11 names exists in the tree',
  ghostVerifications.length === 0,
  `missing: ${ghostVerifications.join(', ')}`,
);

// A document counts as listed when the row's own first cell names it, even if
// another cell documents it instead (`docs/IMPLEMENTATION_STATUS.md` appears in
// the content column because the §11 table's shape is what it prescribes).
const documented = new Set(specDocPaths);
const undocumented = files.filter((path) => !documented.has(path));
check(
  'every document this gate requires is listed in SPEC §11',
  undocumented.length === 0,
  `not in §11: ${undocumented.join(', ')}`,
);

const secretPatterns = [
  /\bsk-[A-Za-z0-9_-]{20,}\b/,
  /\bgh[pousr]_[A-Za-z0-9]{20,}\b/,
  /\bBearer\s+[A-Za-z0-9._~+/=-]{24,}\b/i,
  /-----BEGIN (?:RSA |EC )?PRIVATE KEY-----/,
];
const secretFiles = [...docs.entries()]
  .filter(([, content]) => secretPatterns.some((pattern) => pattern.test(content)))
  .map(([path]) => path);
check('new docs contain no obvious live credential material', secretFiles.length === 0, secretFiles.join(', '));

// Check relative Markdown links when they target repository files.
for (const [source, content] of docs) {
  const broken = [];
  for (const match of content.matchAll(/\]\((\.{1,2}\/[^)#]+)(?:#[^)]*)?\)/g)) {
    const target = join(root, dirname(source), match[1]);
    if (!existsSync(target)) broken.push(match[1]);
  }
  check(`${source} relative file links resolve`, broken.length === 0, [...new Set(broken)].join(', '));
}

console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length) {
  console.error(`Failed checks: ${failures.join(', ')}`);
  process.exit(1);
}
console.log('Required documentation validation passed.');
