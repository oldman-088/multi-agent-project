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
check('UI guide covers tokens, RTL, screen routes, and screenshot limitations',
  ui.includes('--nx-') && /RTL/.test(ui) && /\/chat/.test(ui) && /Screenshots/.test(ui));

const deployment = docs.get('docs/DEPLOYMENT.md');
check('deployment guide distinguishes CI from deploy and records no compose setup',
  deployment.includes('workflow') && /ليس آلية نشر/.test(deployment) && /Docker\/Compose/.test(deployment));

const review = docs.get('docs/security/REVIEW.md');
check('security review records dated scope, findings, and a release decision',
  /2026-11-29/.test(review) && /SEC-0[1-9]/.test(review) && /غير معتمد/.test(review));
const security = docs.get('docs/security/SECURITY.md');
check('security policy covers threat boundaries and mandatory browser prohibitions',
  /نموذج التهديد/.test(security) && /loopback/.test(security) && /CAPTCHA/.test(security));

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
