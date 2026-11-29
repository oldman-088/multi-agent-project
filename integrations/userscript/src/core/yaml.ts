// Minimal, dependency-free YAML subset parser for declarative adapters.
//
// The userscript runs inside a Tampermonkey sandbox with no bundler-provided
// dependencies (SPEC §6 Phase 1.3: "adapters as data"), so it cannot reuse
// js-yaml. The subset below is exactly what an adapter file needs and nothing
// more:
//
//   - block mappings (`key: value`) with arbitrary nesting by indentation;
//   - block sequences (`- value`), including sequences of mappings;
//   - single/double quoted scalars, booleans, integers, null, and `#` comments;
//   - flow sequences of scalars (`[a, b]`).
//
// Anything outside the subset raises `YamlSubsetError` rather than guessing, so a
// malformed adapter is a loud validation error instead of a silent mis-parse.
// `tests/test_userscript_bundle.py` proves the parser agrees with PyYAML on both
// shipped adapter files.

export class YamlSubsetError extends Error {
  readonly line: number;
  constructor(message: string, line: number) {
    super(`${message} (line ${line})`);
    this.name = 'YamlSubsetError';
    this.line = line;
  }
}

export type YamlValue = string | number | boolean | null | YamlValue[] | { [key: string]: YamlValue };
export type YamlMapping = { [key: string]: YamlValue };

interface Line {
  indent: number;
  text: string;
  number: number;
}

/** Strip a trailing unquoted comment. Quoted scalars keep their `#`. */
function stripComment(raw: string): string {
  let quote: '"' | "'" | null = null;
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (quote) {
      if (ch === '\\' && quote === '"') i += 1;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === '#' && (i === 0 || /\s/.test(raw[i - 1]))) return raw.slice(0, i);
  }
  return raw;
}

function splitLines(source: string): Line[] {
  const lines: Line[] = [];
  const rawLines = source.replace(/\r\n?/g, '\n').split('\n');
  for (let i = 0; i < rawLines.length; i += 1) {
    const raw = rawLines[i];
    if (raw.includes('\t')) {
      throw new YamlSubsetError('Tabs are not allowed for indentation', i + 1);
    }
    const withoutComment = stripComment(raw);
    if (withoutComment.trim() === '') continue;
    const indent = withoutComment.length - withoutComment.trimStart().length;
    lines.push({ indent, text: withoutComment.trim(), number: i + 1 });
  }
  return lines;
}

function parseScalar(text: string, line: number): YamlValue {
  const trimmed = text.trim();
  if (trimmed.startsWith('"')) {
    if (!trimmed.endsWith('"') || trimmed.length < 2) {
      throw new YamlSubsetError('Unterminated double-quoted scalar', line);
    }
    const body = trimmed.slice(1, -1);
    return body.replace(/\\(["\\/nrt])/g, (_match, escape: string) => {
      switch (escape) {
        case 'n':
          return '\n';
        case 'r':
          return '\r';
        case 't':
          return '\t';
        default:
          return escape;
      }
    });
  }
  if (trimmed.startsWith("'")) {
    if (!trimmed.endsWith("'") || trimmed.length < 2) {
      throw new YamlSubsetError('Unterminated single-quoted scalar', line);
    }
    return trimmed.slice(1, -1).replace(/''/g, "'");
  }
  if (trimmed.startsWith('[')) {
    if (!trimmed.endsWith(']')) {
      throw new YamlSubsetError('Unterminated flow sequence', line);
    }
    const inner = trimmed.slice(1, -1).trim();
    if (inner === '') return [];
    return inner.split(',').map((part) => parseScalar(part, line));
  }
  if (trimmed === 'true') return true;
  if (trimmed === 'false') return false;
  if (trimmed === 'null' || trimmed === '~') return null;
  if (/^[+-]?\d+$/.test(trimmed)) return Number.parseInt(trimmed, 10);
  if (/^[+-]?\d*\.\d+$/.test(trimmed)) return Number.parseFloat(trimmed);
  return trimmed;
}

/** `key: value` → key/value, or a map entry when there is no inline value. */
function splitMappingEntry(text: string, line: number): { key: string; rest: string } {
  const match = /^([^:]+):(.*)$/.exec(text);
  if (!match) throw new YamlSubsetError(`Expected "key: value", got ${JSON.stringify(text)}`, line);
  const key = match[1].trim().replace(/^["']|["']$/g, '');
  if (key === '') throw new YamlSubsetError('Empty mapping key', line);
  return { key, rest: match[2].trim() };
}

function parseBlock(lines: Line[], index: number, indent: number): [YamlValue, number] {
  if (index >= lines.length) return [null, index];
  const first = lines[index];
  if (first.indent < indent) return [null, index];

  if (first.text.startsWith('- ') || first.text === '-') {
    const sequence: YamlValue[] = [];
    let cursor = index;
    while (cursor < lines.length) {
      const current = lines[cursor];
      if (current.indent !== first.indent) break;
      if (!(current.text.startsWith('- ') || current.text === '-')) break;
      const itemBody = current.text === '-' ? '' : current.text.slice(2).trim();
      if (itemBody === '') {
        const [child, next] = parseBlock(lines, cursor + 1, first.indent + 1);
        sequence.push(child);
        cursor = next;
        continue;
      }
      if (/^[^:"']+:\s/.test(itemBody) || /^[^:"']+:$/.test(itemBody)) {
        // Sequence item that opens a mapping: `- selector: ".x"` with sibling
        // keys indented under the same dash.
        const nested: Line[] = [];
        const childIndent = current.indent + 2;
        nested.push({
          indent: childIndent,
          text: itemBody,
          number: current.number,
        });
        let scan = cursor + 1;
        while (scan < lines.length && lines[scan].indent >= childIndent) {
          nested.push(lines[scan]);
          scan += 1;
        }
        const [mapping] = parseBlock(nested, 0, childIndent);
        sequence.push(mapping);
        cursor = scan;
        continue;
      }
      sequence.push(parseScalar(itemBody, current.number));
      cursor += 1;
    }
    return [sequence, cursor];
  }

  const mapping: YamlMapping = {};
  let cursor = index;
  while (cursor < lines.length) {
    const current = lines[cursor];
    if (current.indent !== first.indent) {
      if (current.indent < first.indent) break;
      throw new YamlSubsetError('Unexpected indentation', current.number);
    }
    if (current.text.startsWith('- ')) break;
    const { key, rest } = splitMappingEntry(current.text, current.number);
    if (rest === '') {
      const next = lines[cursor + 1];
      if (next && next.indent > current.indent) {
        const [child, nextCursor] = parseBlock(lines, cursor + 1, next.indent);
        mapping[key] = child;
        cursor = nextCursor;
      } else if (next && next.indent === current.indent && next.text.startsWith('- ')) {
        // A block sequence may sit at the parent's indentation in real YAML.
        const [child, nextCursor] = parseBlock(lines, cursor + 1, next.indent);
        mapping[key] = child;
        cursor = nextCursor;
      } else {
        mapping[key] = null;
        cursor += 1;
      }
      continue;
    }
    mapping[key] = parseScalar(rest, current.number);
    cursor += 1;
  }
  return [mapping, cursor];
}

/** Parse the documented YAML subset into plain JavaScript values. */
export function parseYamlSubset(source: string): YamlValue {
  const lines = splitLines(source);
  if (lines.length === 0) return {};
  const [value, cursor] = parseBlock(lines, 0, lines[0].indent);
  if (cursor !== lines.length) {
    throw new YamlSubsetError('Unexpected trailing content', lines[cursor].number);
  }
  return value;
}
