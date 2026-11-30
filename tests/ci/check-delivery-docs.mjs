#!/usr/bin/env node
/**
 * Automated test for the operations and delivery documentation.
 *
 * Files under test:
 *   - docs/RUNBOOK.md   (startup steps, prerequisites, failure handling)
 *   - docs/DELIVERY.md  (delivered pieces, deployment plan, operational requirements)
 *
 * Why this test exists: a runbook that is not machine-checked rots the moment the
 * configuration it describes changes. Every assertion below compares what the
 * two documents CLAIM against the configuration that actually exists in the
 * repository (package.json scripts, vite.config.ts, playwright.config.ts,
 * .github/workflows/ci.yml, and the real file tree). A doc that starts to lie —
 * e.g. advertises `docker compose up` while no compose file is committed, or
 * names a `NEXUS_*` variable the pipeline does not set — fails this check.
 *
 * Runs in the `validate` job of ci.yml (and locally with plain `node`), using
 * Node built-ins only: no dependency install is needed, so the gate can never
 * fail for a missing package (AGENTS.md E49).
 *
 * Convention enforced: `[pending]` is the in-doc marker meaning "referenced for
 * architectural completeness, not delivered in this repository yet". Any
 * back-ticked repository path that does not exist MUST carry the marker on the
 * same line. That is what keeps the docs honest about missing slices.
 */

import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = join(here, '..', '..');
const RUNBOOK_PATH = join(repoRoot, 'docs', 'RUNBOOK.md');
const DELIVERY_PATH = join(repoRoot, 'docs', 'DELIVERY.md');

const PENDING_MARKER = '[pending]';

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

function section(name, body) {
  console.log(`\n${name}`);
  body();
}

function read(path, label) {
  try {
    return readFileSync(path, 'utf8');
  } catch (err) {
    failures.push(`${label} is readable`);
    console.error(`Cannot read ${path}: ${err.message}`);
    return null;
  }
}

const runbook = read(RUNBOOK_PATH, 'docs/RUNBOOK.md');
const delivery = read(DELIVERY_PATH, 'docs/DELIVERY.md');
if (runbook === null || delivery === null) {
  console.error('\nRequired documentation is missing; cannot continue validation.');
  process.exit(1);
}

const pkg = JSON.parse(readFileSync(join(repoRoot, 'package.json'), 'utf8'));
const workflow = readFileSync(join(repoRoot, '.github', 'workflows', 'ci.yml'), 'utf8');
const viteConfig = readFileSync(join(repoRoot, 'vite.config.ts'), 'utf8');
const playwrightConfig = readFileSync(join(repoRoot, 'playwright.config.ts'), 'utf8');
const docs = new Map([
  ['docs/RUNBOOK.md', runbook],
  ['docs/DELIVERY.md', delivery],
]);

// Ground truth the docs must agree with: does the repository ship any container
// configuration at all? Every consistency claim about "the current container
// configuration" is checked against this, not against what the docs assert.
const COMPOSE_FILENAMES = ['docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml'];
const containerGroundTruth = {
  hasCompose: COMPOSE_FILENAMES.some((f) => existsSync(join(repoRoot, f))),
  hasDockerfile: existsSync(join(repoRoot, 'Dockerfile')) || existsSync(join(repoRoot, 'infrastructure')),
};
containerGroundTruth.present = containerGroundTruth.hasCompose || containerGroundTruth.hasDockerfile;

/** Headings of a markdown document (level + text). */
function headings(markdown) {
  const found = [];
  for (const match of markdown.matchAll(/^(#{1,6})\s+(.+?)\s*$/gm)) {
    found.push({ level: match[1].length, text: match[2].trim() });
  }
  return found;
}

/**
 * True when some heading of the document matches `pattern`. Headings are written
 * bilingually in these docs ("خطوات التشغيل — …"), so matching the heading text
 * (instead of an exact line) accepts Arabic or English wording alike.
 */
function hasHeading(markdown, pattern) {
  return headings(markdown).some((h) => pattern.test(h.text));
}

/** Lines of a document, so an assertion can be scoped to one line. */
function lines(markdown) {
  return markdown.split('\n');
}

/** Back-ticked tokens that look like repository file paths. */
const PATH_TOKEN = /^[A-Za-z0-9_.\-/]+\.(?:md|py|pyi|ts|tsx|js|jsx|mjs|cjs|json|ya?ml|sh|toml|html|css|ini|db|sqlite3)$/;

function repoPathClaims(markdown) {
  const claims = [];
  for (const line of lines(markdown)) {
    for (const match of line.matchAll(/`([^`\s]+)`/g)) {
      const token = match[1];
      if (!PATH_TOKEN.test(token)) continue;
      // Only repository-relative paths: skip absolute paths, URLs and
      // module/import specifiers (`backend.app.main:app` has no slash form).
      if (token.startsWith('/') || token.includes('://') || !token.includes('/')) continue;
      claims.push({ token, line });
    }
  }
  return claims;
}

/* -------------------------------------------------------------------------- */
section('Deliverable files', () => {
  for (const [label, markdown] of docs) {
    check(`${label} exists and is non-trivial`, markdown.length > 6_000, `${markdown.length} bytes`);
    check(
      `${label} is structured (>= 8 markdown headings)`,
      headings(markdown).length >= 8,
      `${headings(markdown).length} headings`,
    );
  }
});

/* -------------------------------------------------------------------------- */
section('RUNBOOK structure (startup + prerequisites + failure handling)', () => {
  check(
    'has a prerequisites section (الاشتراطات / Prerequisites)',
    hasHeading(runbook, /الاشتراطات|Prerequisite/i),
  );
  check(
    'has a startup-steps section (خطوات التشغيل / startup)',
    hasHeading(runbook, /خطوات التشغيل|خطوات|Startup|start/i),
  );
  check(
    'has a troubleshooting section (التعامل مع الأعطال / Troubleshooting)',
    hasHeading(runbook, /الأعطال|Troubleshoot/i),
  );
  check(
    'has an escalation / stop-conditions section (التصعيد / Escalation)',
    hasHeading(runbook, /التصعيد|Escalation/i),
  );
  check(
    'has a verification log of commands actually run (التحقّق)',
    hasHeading(runbook, /التحق|Verification|verification/i),
  );
  check(
    'documents the ports the stack actually uses',
    /3000/.test(runbook) && /8000/.test(runbook),
  );
  check(
    'documents a health check command',
    runbook.includes('api/health') && /curl/.test(runbook),
  );
  check(
    'documents the quality gate entry point',
    runbook.includes('scripts/check.sh') && runbook.includes('CHECK PASSED'),
  );
  check(
    'explains the [pending] marker it relies on',
    runbook.includes(PENDING_MARKER) && /غير (?:مسلَّم|مُسلَّم)|لم يُسلَّم|not delivered/i.test(runbook),
  );

  const troubleshooting = lines(runbook).filter(
    (l) => l.trim().startsWith('|') && l.includes('|') && !/^\|\s*---/.test(l),
  );
  check(
    'troubleshooting table lists >= 12 symptom→action rows',
    troubleshooting.length >= 12,
    `${troubleshooting.length} table rows in total`,
  );
});

/* -------------------------------------------------------------------------- */
section('DELIVERY structure (delivered pieces + deployment plan + ops requirements)', () => {
  check(
    'has a delivered-pieces section (القطع المنجزة)',
    hasHeading(delivery, /القطع المنجزة|Delivered pieces/i),
  );
  check(
    'has a deployment-plan section (خطة النشر)',
    hasHeading(delivery, /خطة النشر|Deployment plan/i),
  );
  check(
    'has an operational-requirements section (المتطلبات التشغيلية)',
    hasHeading(delivery, /المتطلبات التشغيلية|Operational requirements/i),
  );
  check(
    'has a container-compliance statement',
    hasHeading(delivery, /تكوين الحاويات|Container/i),
  );
  check(
    'has a final-verification section with real results',
    hasHeading(delivery, /الفحص النهائي|Final verification/i) &&
      delivery.includes('CHECK PASSED'),
  );
  check(
    'has an acceptance checklist',
    hasHeading(delivery, /قائمة تحقّق القبول|Acceptance checklist/i),
  );
  check(
    'states the base commit it was written against',
    /^[0-9a-f]{40}$/m.test(delivery.match(/`([0-9a-f]{40})`/)?.[1] ?? ''),
  );
  check(
    'names the AATM task id it delivers',
    delivery.includes('AATM-24930b64-b032-4d0c-aefe-0bc279492d99'),
  );
});

/* -------------------------------------------------------------------------- */
section('Consistency with the real package scripts', () => {
  const scripts = Object.keys(pkg.scripts ?? {});
  check('package.json declares scripts to gate against', scripts.length > 0);

  // Every `npm run <script>` the docs tell an operator to run must exist.
  const referenced = new Set();
  for (const [, markdown] of docs) {
    for (const match of markdown.matchAll(/npm\s+run\s+([a-zA-Z0-9:_-]+)/g)) {
      referenced.add(match[1]);
    }
  }
  const unknownScripts = [...referenced].filter((name) => !(name in (pkg.scripts ?? {})));
  check(
    'docs reference only npm scripts that exist',
    unknownScripts.length === 0,
    `unknown: ${unknownScripts.join(', ')}`,
  );
  check(
    'docs reference the dev-server entry point CI uses',
    referenced.has('dev') || referenced.has('start:frontend'),
    `referenced: ${[...referenced].join(', ')}`,
  );
  // CI prefers `start:frontend`, falls back to `dev`; the docs must not
  // promise a script the frontend slice does not provide.
  const ciPrefers = [...workflow.matchAll(/p\.scripts\['([^']+)'\]/g)].map((m) => m[1]);
  const missingFromPkg = ciPrefers.filter((name) => !(name in (pkg.scripts ?? {})));
  check(
    'scripts CI prefers are all present in package.json',
    missingFromPkg.length === 0,
    `missing: ${missingFromPkg.join(', ')}`,
  );
});

/* -------------------------------------------------------------------------- */
section('Consistency with vite / playwright / CI configuration', () => {
  const vitePort = viteConfig.match(/port:\s*(\d+)/)?.[1];
  const basePort = playwrightConfig.match(/localhost:(\d+)/)?.[1];
  check('frontend dev port is resolvable from vite.config.ts', Boolean(vitePort), `${vitePort}`);
  check(
    'runbook states the same frontend port as vite.config.ts',
    Boolean(vitePort) && runbook.includes(`:${vitePort}`),
    `vite port ${vitePort}`,
  );
  check(
    'runbook states the same port for the frontend as playwright.config.ts',
    Boolean(basePort) && runbook.includes(basePort),
    `playwright base port ${basePort}`,
  );
  check(
    'runbook keeps the CI backend origin aligned with the vite proxy target',
    /127\.0\.0\.1:8000/.test(viteConfig) && runbook.includes('127.0.0.1:8000'),
  );

  // Every NEXUS_* variable the pipeline sets must be documented, and the docs
  // must not invent NEXUS_* variables the pipeline does not know.
  const ciVars = new Set([...workflow.matchAll(/\b(NEXUS_[A-Z0-9_]+)\b/g)].map((m) => m[1]));
  const docVars = new Set();
  for (const [, markdown] of docs) {
    for (const match of markdown.matchAll(/\b(NEXUS_[A-Z0-9_]+)\b/g)) docVars.add(match[1]);
  }
  check('the CI workflow defines NEXUS_* variables to compare against', ciVars.size > 0);
  const undocumented = [...ciVars].filter((v) => !docVars.has(v));
  check(
    'every NEXUS_* variable the pipeline sets is documented',
    undocumented.length === 0,
    `undocumented: ${undocumented.join(', ')}`,
  );
  const invented = [...docVars].filter((v) => !ciVars.has(v));
  check(
    'docs invent no NEXUS_* variable the pipeline does not set',
    invented.length === 0,
    `invented: ${invented.join(', ')}`,
  );

  // The CI job ids named in the docs must be the jobs that actually exist.
  const ciJobs = new Set([...workflow.matchAll(/^ {2}([a-z][a-z0-9_-]*):\s*$/gm)].map((m) => m[1]));
  check('ci.yml exposes its jobs to compare against', ciJobs.size >= 4, [...ciJobs].join(', '));
  const jobNames = new Set();
  for (const [, markdown] of docs) {
    for (const match of markdown.matchAll(/`(validate|typecheck|check|e2e)`/g)) {
      jobNames.add(match[1]);
    }
  }
  const ghostJobs = [...jobNames].filter((name) => !ciJobs.has(name));
  check(
    'docs name only CI jobs that exist',
    ghostJobs.length === 0,
    `not in ci.yml: ${ghostJobs.join(', ')}`,
  );
});

/* -------------------------------------------------------------------------- */
section('Repository-path claims (delivered vs [pending])', () => {
  // A build output is legitimately absent from a fresh checkout, so a doc may
  // name one only as an artifact of a command. The allow-list is the
  // repository's OWN ignore rules — nothing more.
  const ignoredDirs = readFileSync(join(repoRoot, '.gitignore'), 'utf8')
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#') && l.endsWith('/'))
    .map((l) => l.replace(/\/+$/, ''));
  const isGeneratedArtifact = (rel) =>
    ignoredDirs.some((d) => rel === d || rel.startsWith(`${d}/`));
  console.log(`  ℹ️ generated-artifact roots taken from .gitignore: ${ignoredDirs.join(', ')}`);

  for (const [label, markdown] of docs) {
    const claims = repoPathClaims(markdown);
    check(`${label} makes path claims to audit`, claims.length > 0, `${claims.length} claims`);
    const unmarked = claims
      .filter(({ token, line }) => {
        if (existsSync(join(repoRoot, token)) || line.includes(PENDING_MARKER)) return false;
        // A git-ignored build output may be named, but only as an output.
        return !(
          isGeneratedArtifact(token) && /مخرجات|أثر البناء|مبنيّ|مُبن|build output|generated/i.test(line)
        );
      })
      .map(({ token }) => token);
    check(
      `${label}: every path it names exists or is marked ${PENDING_MARKER}`,
      unmarked.length === 0,
      `unmarked missing paths: ${[...new Set(unmarked)].join(', ')}`,
    );
  }
  // The marker itself must be documented, not just used.
  check(
    'docs explain what [pending] means',
    lines(runbook).some((l) => l.includes('دليل العلامات') || /legend/i.test(l)),
  );
});

/* -------------------------------------------------------------------------- */
section('Container-configuration consistency', () => {
  console.log(
    `  ℹ️ repository container configuration: compose=${containerGroundTruth.hasCompose} ` +
      `dockerfile/infrastructure=${containerGroundTruth.hasDockerfile}`,
  );

  // An *executable* container command (in a code fence or inline backticks) may
  // only be presented as runnable when the repository actually ships a compose
  // file. Prose that merely names Dockerfiles or prohibits a command stays out
  // of scope — the rule targets operator instructions, not vocabulary.
  const CONTAINER_COMMAND = /\bdocker\s+(?:compose\s+(?:up|down|build|ps|logs|config|exec|run)|build|run)\b/i;
  const HONEST_MARK = new RegExp(
    [
      PENDING_MARKER.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), // literal, not a char class
      'غير متوفر',
      'غير موجودة',
      'غير موجود',
      'غير متاح',
      'لا يوجد',
      'لا تُشغَّل',
      'لا يُنفَّذ',
      'لا وسيلة',
      'يمنع',
      'not available',
      'unavailable',
      'is not available',
    ].join('|'),
    'i',
  );

  function containerCommands(markdown) {
    const out = [];
    let inFence = false;
    for (const line of lines(markdown)) {
      if (/^\s*```/.test(line)) {
        inFence = !inFence;
        continue;
      }
      const insideBackticks = [...line.matchAll(/`([^`]*)`/g)].map((m) => m[1]);
      const candidates = inFence ? [line] : insideBackticks;
      for (const candidate of candidates) {
        if (CONTAINER_COMMAND.test(candidate)) out.push(line.trim());
      }
    }
    return out;
  }

  for (const [label, markdown] of docs) {
    const commands = containerCommands(markdown);
    const dishonest = commands.filter(
      (line) => (containerGroundTruth.present ? false : !HONEST_MARK.test(line)),
    );
    check(
      containerGroundTruth.present
        ? `${label}: container commands match the shipped compose configuration`
        : `${label}: no container command is presented as runnable while none is configured`,
      dishonest.length === 0,
      `lines to mark ${PENDING_MARKER}: ${dishonest.slice(0, 3).map((l) => l.slice(0, 70)).join(' ⏎ ')}`,
    );
    console.log(`  ℹ️ ${label}: ${commands.length} container command line(s) audited`);
  }

  if (!containerGroundTruth.present) {
    // The docs must say so out loud, in the runbook section about containers
    // and in the delivery compliance statement.
    const runbookHasContainerSection = hasHeading(runbook, /الحاويات|Container/i);
    const deliveryHasContainerSection = hasHeading(delivery, /الحاويات|Container/i);
    check('RUNBOOK has a containers section that states the real status', runbookHasContainerSection);
    check('DELIVERY has a container-compliance section', deliveryHasContainerSection);
    check(
      'RUNBOOK states plainly that no container configuration exists',
      /لا يوجد تكوين حاويات|no container configuration/i.test(runbook),
    );
    check(
      'container tasks from the task register are cited as the pending owner',
      /AATM-ed0b0d16|AATM-d899439f|AATM-dbde89d3/.test(runbook) &&
        /AATM-ed0b0d16|AATM-d899439f|AATM-dbde89d3/.test(delivery),
    );
  }
});

/* -------------------------------------------------------------------------- */
section('RUNBOOK does not claim the delivered backend is still pending', () => {
  // RUNBOOK §12.5: when the book contradicts the tree, fix the doc AND add the
  // check that keeps the contradiction from coming back. The backend slice
  // (backend/app/main.py + backend/alembic.ini) ships and the containers boot it
  // (RUNBOOK §5/§6), so no RUNBOOK line may pair those artifacts with a pending
  // or "not delivered" marker. DELIVERY.md is deliberately out of scope: its
  // banner declares it a historical snapshot whose tables were not all corrected.
  const runbookLines = lines(runbook);
  const deliveredBackend = ['backend/app/main.py', 'backend.app.main', 'backend/alembic.ini'];
  const stale = runbookLines.filter(
    (line) =>
      deliveredBackend.some((token) => line.includes(token)) &&
      (line.includes(PENDING_MARKER) || /غير مسلَّم|غير مُسلَّم/.test(line)),
  );
  check(
    'RUNBOOK never marks the delivered backend files as not delivered',
    stale.length === 0,
    stale.map((l) => l.trim().slice(0, 80)).join(' ⏎ '),
  );
  check(
    'RUNBOOK prerequisites no longer say the backend is still awaiting delivery',
    !runbook.includes('وستلزم الخلفية عند تسليمها'),
  );
});

/* -------------------------------------------------------------------------- */
section('No contradiction with docs/SPEC.md', () => {
  const contractPath = 'docs/ORCHESTRATION.md';
  const spec = readFileSync(join(repoRoot, 'docs', 'SPEC.md'), 'utf8');

  // 1. Both docs point at the authoritative spec instead of replacing it.
  check('RUNBOOK references docs/SPEC.md', runbook.includes('docs/SPEC.md'));
  check('DELIVERY references docs/SPEC.md', delivery.includes('docs/SPEC.md'));

  // 2. `docs/ORCHESTRATION.md` is the ONLY task-manifest contract of the
  //    project (its own change rule forbids a second one at any other path),
  //    so no delivered doc may present itself as that contract.
  const selfDeclared = [...docs.entries()].flatMap(([label, markdown]) =>
    headings(markdown)
      .filter((h) => /^\s*(عقد|contract)\b.*(سجل المهام|task[- ]manifest)/i.test(h.text))
      .map((h) => `${label}: "${h.text.slice(0, 60)}"`),
  );
  check(
    'no delivered doc declares itself the task-manifest contract',
    selfDeclared.length === 0,
    selfDeclared.join(' | '),
  );
  const secondContractH1 = [...docs.keys()]
    .filter((rel) => /^#\s+.*(task manifest contract)/im.test(readFileSync(join(repoRoot, rel), 'utf8')))
    .filter((rel) => rel !== contractPath);
  check(
    `no second task-manifest contract H1 exists outside ${contractPath}`,
    secondContractH1.length === 0,
    secondContractH1.join(', '),
  );
  check('RUNBOOK cites the shared contract docs/ORCHESTRATION.md', runbook.includes(contractPath));

  // 3. Secret handling: neither doc may tell the operator to commit a secret.
  const secretSmell = [...docs.entries()].flatMap(([label, markdown]) =>
    lines(markdown)
      .filter((l) => /git add\s+\.env|echo\s+["']?[A-Za-z0-9_]{32,}/.test(l))
      .map((l) => `${label}: ${l.trim().slice(0, 60)}`),
  );
  check('no doc instructs committing a secret or a .env file', secretSmell.length === 0, secretSmell.join(' | '));

  // 4. Security invariant inherited from SPEC §3.2: the local browser bridge
  //    binds to loopback only. A doc line may mention the non-loopback bind
  //    ONLY to prohibit it. Match on the full line, then trim for the report —
  //    trimming first would cut the prohibition word and fake a failure.
  const unsafeBind = [...docs.values()]
    .flatMap((markdown) => lines(markdown))
    .filter((line) => /(bridge|الجسر)/i.test(line) && /0\.0\.0\.0/.test(line))
    .filter((line) => !/لا |never|not |يُخالف|يرفض|forbid|ممنوع/i.test(line))
    .map((l) => l.trim().slice(0, 70));
  check('no doc advises binding the bridge to all interfaces', unsafeBind.length === 0, unsafeBind.join(' | '));

  // 5. Honesty about skipped checks (SPEC §3.3): the docs must record what was
  //    NOT verified rather than implying full coverage.
  check(
    'RUNBOOK records what could not be verified',
    /لم يُتح فحصه|لم يُنفَّذ|غير متوفر/.test(runbook),
  );
  check(
    'DELIVERY records the not-executed checks (E2E / containers)',
    /playwright[\s\S]{0,200}لم يُنفَّذ|⛔/.test(delivery),
  );

  // 6. SPEC §11 lists documentation the project must keep current. Anything on
  //    that list that the repository does not ship yet must be acknowledged in
  //    the delivery documents, so a spec-mandated artifact can never be
  //    silently ignored by the very documents that describe the delivery.
  const specDocs = new Set([...spec.matchAll(/`(docs\/[A-Za-z0-9_./-]+\.md)`/g)].map((m) => m[1]));
  check(
    'the spec cites enough doc paths for this audit to mean something',
    specDocs.size >= 5,
    `${specDocs.size} cited`,
  );
  const missingSpecDocs = [...specDocs].filter((rel) => !existsSync(join(repoRoot, rel)));
  const unacknowledged = missingSpecDocs.filter(
    (rel) => !delivery.includes(rel) && !runbook.includes(rel),
  );
  check(
    'every spec-mandated doc still missing is acknowledged as [pending]',
    unacknowledged.length === 0,
    `unacknowledged: ${unacknowledged.join(', ')}`,
  );
  const unmarkedMissing = missingSpecDocs.filter((rel) =>
    [...docs.values()].some((markdown) =>
      lines(markdown).some((l) => l.includes(rel) && !l.includes(PENDING_MARKER)),
    ),
  );
  check(
    'every mention of a missing spec-mandated doc carries the [pending] marker',
    unmarkedMissing.length === 0,
    `unmarked: ${unmarkedMissing.join(', ')}`,
  );

  // 7. SPEC §10 promises infrastructure/docker + a root compose file. While
  //    neither exists, the docs may only refer to them as a target.
  if (!containerGroundTruth.present) {
    check(
      'infrastructure/docker is mentioned only as a [pending] target path',
      ![...docs.values()].some((m) => /infrastructure\/docker/.test(m) && !m.includes(PENDING_MARKER)),
    );
    check(
      'the spec §10 layout still lists a compose file (so the gap is a real gap)',
      /docker-compose\.yml/.test(spec),
    );
  }
});

/* -------------------------------------------------------------------------- */
console.log(`\n${passed} passed, ${failures.length} failed.`);
if (failures.length > 0) {
  console.error('Failed checks:');
  for (const f of failures) console.error(`  - ${f}`);
  process.exit(1);
}
console.log('Operations/delivery documentation validation passed.');
