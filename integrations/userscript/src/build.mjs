#!/usr/bin/env node
/**
 * Dependency-free bundler for the NEXUS userscript (SPEC §6 Phase 1.3).
 *
 * Why a hand-written bundler instead of esbuild/rollup-plus-plugin:
 *   - the userscript must stay installable as ONE file with no `require`, no import
 *     maps, and no runtime module loader;
 *   - the adapter YAML files must be embedded so a freshly installed script can talk
 *     to the bridge before it has fetched anything;
 *   - no new dependency may be needed, because the CI `typecheck` job installs with
 *     `npm ci` and must be able to run this build with what is already there.
 *
 * Type stripping is delegated to the TypeScript compiler that already backs
 * `npm run typecheck` (`ts.transpileModule`), so the bundler never has to guess at
 * TypeScript syntax. Module linking is the only thing this file does itself, and it
 * supports exactly the syntax `src/` uses:
 *   - relative imports of named bindings (`import { a, b as c } from './x'`);
 *   - `export function|class|const|let|var` declarations.
 *
 * This is an ESM module (top-level `await` for the lazy compiler import).
 *
 * Output: `integrations/userscript/dist/nexus.user.js` — one IIFE with the
 * Tampermonkey metadata block and the validated `adapters/*.yaml` inlined.
 */

import { readFileSync, writeFileSync, mkdirSync, readdirSync, existsSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

// Resolved lazily so a missing dependency produces an actionable message instead of a
// raw ERR_MODULE_NOT_FOUND. Type stripping is delegated to the TypeScript compiler that
// already backs `npm run typecheck`; nothing else in package.json is needed.
let ts;
try {
  ts = (await import('typescript')).default;
} catch {
  console.error(
    'integrations/userscript/src/build.mjs needs the "typescript" dev dependency.\n' +
      'Run `npm ci` from the repository root (the CI typecheck job does this), then retry.\n' +
      'The userscript bundle is a build artifact: it is only needed for the bundle\n' +
      'contract tests, not to read the userscript source.',
  );
  process.exit(2);
}

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..'); // integrations/userscript
const repoRoot = resolve(root, '..', '..');
const srcDir = join(root, 'src');
const adaptersDir = join(root, 'adapters');
const outFile = join(root, 'dist', 'nexus.user.js');

export const METADATA_HEADER = `// ==UserScript==
// @name         NEXUS Agent OS — Local Browser Bridge client
// @namespace    https://nexus.local/userscript
// @version      1.0.0
// @description  User-paired loopback bridge client: submits prompts through the visible provider UI, streams the reply back, and never touches cookies, credentials, or verification screens.
// @author       NEXUS Agent OS
// @match        http://mock.local/*
// @match        http://127.0.0.1:3000/*
// @match        http://localhost:3000/*
// @grant        GM_getValue
// @grant        GM_setValue
// @connect      127.0.0.1
// @run-at       document-idle
// @noframes
// ==/UserScript==
`;

const TRANSPILE_OPTIONS = {
  target: ts.ScriptTarget.ES2020,
  module: ts.ModuleKind.ESNext,
  removeComments: false,
  isolatedModules: true,
  importHelpers: false,
};

/** Transpile one TypeScript module to ESM JavaScript with the project's compiler. */
export function transpile(source, fileName) {
  const result = ts.transpileModule(source, {
    fileName,
    compilerOptions: TRANSPILE_OPTIONS,
    reportDiagnostics: true,
  });
  const errors = (result.diagnostics ?? []).filter(
    (diagnostic) => diagnostic.category === ts.DiagnosticCategory.Error,
  );
  if (errors.length > 0) {
    const message = errors
      .map((diagnostic) => ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n'))
      .join('; ');
    throw new Error(`${fileName}: ${message}`);
  }
  return result.outputText;
}

/** All `import { … } from '…'` statements left after transpilation. */
export function parseImports(source) {
  const imports = [];
  const pattern = /import\s+\{([^}]*)\}\s+from\s+['"]([^'"]+)['"];?/g;
  let match;
  while ((match = pattern.exec(source)) !== null) {
    const names = match[1]
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean)
      .map((part) => {
        const [imported, local] = part.split(/\s+as\s+/).map((value) => value.trim());
        return { imported, local: local ?? imported };
      });
    imports.push({ specifier: match[2], names });
  }
  if (/^\s*import\s+[^{]/m.test(source.replace(pattern, ''))) {
    throw new Error('default and namespace imports are not supported in the userscript bundle');
  }
  return imports;
}

function resolveSpecifier(specifier, fromFile) {
  if (!specifier.startsWith('.')) {
    throw new Error(
      `${relative(repoRoot, fromFile)}: bare import "${specifier}" cannot be bundled for a userscript`,
    );
  }
  const base = resolve(dirname(fromFile), specifier);
  for (const candidate of [`${base}.ts`, join(base, 'index.ts')]) {
    if (existsSync(candidate)) return candidate;
  }
  throw new Error(`${relative(repoRoot, fromFile)}: cannot resolve "${specifier}"`);
}

function toModuleId(file) {
  return relative(srcDir, file).replaceAll('\\', '/');
}

/** Flatten the module graph from `entry` into dependency-ordered factories. */
function bundleModules(entry) {
  const order = [];
  const seen = new Set();

  function visit(file) {
    if (seen.has(file)) return;
    seen.add(file);
    const imports = parseImports(transpile(readFileSync(file, 'utf8'), file));
    for (const statement of imports) visit(resolveSpecifier(statement.specifier, file));
    order.push({ file, imports });
  }

  visit(entry);

  const chunks = order.map(({ file, imports }) => {
    let body = transpile(readFileSync(file, 'utf8'), file);

    body = body.replace(
      /import\s+\{([^}]*)\}\s+from\s+['"]([^'"]+)['"];?/g,
      (_match, named, specifier) => {
        const target = toModuleId(resolveSpecifier(specifier, file));
        const bindings = named
          .split(',')
          .map((part) => part.trim())
          .filter(Boolean)
          .map((part) => part.replace(/\s+as\s+/, ': '));
        return `const { ${bindings.join(', ')} } = __require(${JSON.stringify(target)});`;
      },
    );

    const exported = new Set();
    body = body.replace(
      /^export\s+(async\s+function|function|class|const|let|var)\s+([\w$]+)/gm,
      (_match, kind, name) => {
        exported.add(name);
        return `${kind} ${name}`;
      },
    );
    const leftover = body.match(/^export\s.*$/m);
    if (leftover) throw new Error(`${file}: unsupported export syntax: ${leftover[0]}`);

    const id = toModuleId(file);
    return (
      `// ─── ${id} ${'─'.repeat(Math.max(0, 60 - id.length))}\n` +
      `__register(${JSON.stringify(id)}, function () {\n${body}\n` +
      `return { ${[...exported].join(', ')} };\n});`
    );
  });

  return { chunks, entryId: toModuleId(entry) };
}

/** Read every `adapters/*.yaml` so the bundle works before the first bridge frame. */
export function embedAdapters() {
  const map = {};
  if (!existsSync(adaptersDir)) return map;
  for (const name of readdirSync(adaptersDir).sort()) {
    if (!name.endsWith('.yaml')) continue;
    map[name.replace(/\.yaml$/, '')] = readFileSync(join(adaptersDir, name), 'utf8');
  }
  return map;
}

export function build({ write = true } = {}) {
  const { chunks, entryId } = bundleModules(join(srcDir, 'main.ts'));
  const adapters = embedAdapters();
  if (!adapters.mock) {
    throw new Error('adapters/mock.yaml is missing; the bundle must embed it (SPEC §6 Phase 1.3)');
  }

  const prelude = `/* NEXUS Agent OS userscript bundle — generated by integrations/userscript/src/build.mjs.
 * Source of truth: integrations/userscript/src/**. Do not edit this file by hand.
 * Adapters embedded: ${Object.keys(adapters).join(', ')} (validated at build time by
 * tests/test_userscript_bundle.py and integrations/userscript/tests/adapter.test.ts).
 */
${METADATA_HEADER}(function () {
'use strict';
const __NEXUS_EMBEDDED_ADAPTERS__ = Object.freeze(${JSON.stringify(adapters, null, 2)});
const __modules = Object.create(null);
const __factories = Object.create(null);
function __register(id, factory) { __factories[id] = factory; }
function __require(id) {
  if (!(id in __modules)) __modules[id] = __factories[id]();
  return __modules[id];
}`;

  const bootstrap = `/* entry */
__require(${JSON.stringify(entryId)});
})();`;

  const bundle = [prelude, ...chunks, bootstrap].join('\n\n');
  if (write) {
    mkdirSync(dirname(outFile), { recursive: true });
    writeFileSync(outFile, bundle, 'utf8');
  }
  return { bundle, outFile, adapters, modules: chunks.length };
}

const invokedDirectly = process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (invokedDirectly) {
  const { outFile: written, modules, adapters } = build();
  console.log(
    `built ${relative(repoRoot, written)} from ${modules} modules ` +
      `(${Object.keys(adapters).join(', ')} adapters embedded)`,
  );
}
