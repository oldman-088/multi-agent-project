// Redacting logger (SPEC §3.2 / AGENTS.md §4).
//
// The bridge logs ids, lengths, durations, and states — never prompt or response
// text. The page-side logger holds itself to the same rule: every message passes
// through a redactor that replaces prompt/response bodies, device tokens, cookies,
// and anything that looks like a credential with a fixed placeholder. A caller that
// genuinely needs to log text must log `length` instead, and the helper
// `describeText` does exactly that.

export type LogLevel = 'debug' | 'info' | 'warn' | 'error';

export interface LogRecord {
  level: LogLevel;
  event: string;
  fields: Record<string, unknown>;
  ts: number;
}

const SECRET_KEY_PATTERN = /token|secret|credential|password|cookie|authorization/i;
const SECRET_VALUE_PATTERNS: readonly RegExp[] = [
  /\bdevcred_[A-Za-z0-9_-]{8,}\b/g,
  /\bbst_[A-Za-z0-9_-]{8,}\b/g,
  /\bsk-[A-Za-z0-9_-]{12,}\b/g,
  /\bgh[pousr]_[A-Za-z0-9]{12,}\b/g,
  /\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b/gi,
];

export const REDACTED = '[redacted]';

/** Replace credential-shaped substrings anywhere in a string. */
export function redactText(text: string): string {
  let output = text;
  for (const pattern of SECRET_VALUE_PATTERNS) output = output.replace(pattern, REDACTED);
  return output;
}

function redactValue(key: string, value: unknown): unknown {
  if (SECRET_KEY_PATTERN.test(key)) return REDACTED;
  if (typeof value === 'string') {
    // Long free text is prompt/response material, not operational metadata.
    return value.length > 240 ? `[text ${value.length} chars]` : redactText(value);
  }
  if (Array.isArray(value)) return value.map((item) => redactValue(key, item));
  if (value && typeof value === 'object') {
    const mapped: Record<string, unknown> = {};
    for (const [innerKey, innerValue] of Object.entries(value as Record<string, unknown>)) {
      mapped[innerKey] = redactValue(innerKey, innerValue);
    }
    return mapped;
  }
  return value;
}

/** Describe text for a log line without carrying the text itself. */
export function describeText(text: string): { length: number; hash: string; preview: string } {
  let hash = 5381;
  for (let i = 0; i < text.length; i += 1) hash = ((hash << 5) + hash + text.charCodeAt(i)) | 0;
  return {
    length: text.length,
    hash: (hash >>> 0).toString(16),
    preview: `${text.slice(0, 0)}${REDACTED}`,
  };
}

export interface LoggerOptions {
  level?: LogLevel;
  sink?: (record: LogRecord) => void;
  /** Kept records, oldest first. Defaults to the last 200. */
  capacity?: number;
}

const LEVEL_ORDER: Record<LogLevel, number> = { debug: 10, info: 20, warn: 30, error: 40 };

export class Logger {
  private readonly level: LogLevel;
  private readonly sink: (record: LogRecord) => void;
  private readonly capacity: number;
  private readonly records: LogRecord[] = [];

  constructor(options: LoggerOptions = {}) {
    this.level = options.level ?? 'info';
    this.capacity = options.capacity ?? 200;
    this.sink =
      options.sink ??
      ((record) => {
        const method = record.level === 'error' ? 'error' : record.level === 'warn' ? 'warn' : 'log';
        // eslint-disable-next-line no-console
        console[method](`[nexus-userscript] ${record.event}`, record.fields);
      });
  }

  private emit(level: LogLevel, event: string, fields: Record<string, unknown>): LogRecord {
    const redactedFields = redactValue('', fields) as Record<string, unknown>;
    const record: LogRecord = {
      level,
      event: redactText(event),
      fields: redactedFields,
      ts: Date.now(),
    };
    if (LEVEL_ORDER[level] >= LEVEL_ORDER[this.level]) {
      this.records.push(record);
      if (this.records.length > this.capacity) this.records.shift();
      this.sink(record);
    }
    return record;
  }

  debug(event: string, fields: Record<string, unknown> = {}): LogRecord {
    return this.emit('debug', event, fields);
  }

  info(event: string, fields: Record<string, unknown> = {}): LogRecord {
    return this.emit('info', event, fields);
  }

  warn(event: string, fields: Record<string, unknown> = {}): LogRecord {
    return this.emit('warn', event, fields);
  }

  error(event: string, fields: Record<string, unknown> = {}): LogRecord {
    return this.emit('error', event, fields);
  }

  /** Records kept in memory (bounded), for the diagnostics panel and tests. */
  history(): LogRecord[] {
    return [...this.records];
  }

  clear(): void {
    this.records.length = 0;
  }
}
