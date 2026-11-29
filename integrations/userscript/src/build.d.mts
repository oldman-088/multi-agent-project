// Type surface of `build.mjs`, so the bundle test type-checks without `checkJs`.
export interface BuiltBundle {
  bundle: string;
  outFile: string;
  modules: number;
  adapters: Record<string, string>;
}
export function build(options?: { write?: boolean }): BuiltBundle;
export function transpile(source: string, fileName: string): string;
export function parseImports(
  source: string,
): { specifier: string; names: { imported: string; local: string }[] }[];
export function embedAdapters(): Record<string, string>;
export const METADATA_HEADER: string;
