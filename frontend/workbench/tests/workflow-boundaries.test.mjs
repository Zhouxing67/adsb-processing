import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, resolve, relative } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';
import { tmpdir } from 'node:os';

const root = fileURLToPath(new URL('../src/', import.meta.url));
function runtimeImports(file) {
  const source = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true);
  const imports = [];
  function visit(node) {
    if (ts.isImportDeclaration(node)) {
      const clause = node.importClause;
      const names = clause?.namedBindings;
      const typesOnly = clause?.isTypeOnly || (!clause?.name && names && ts.isNamedImports(names)
        && names.elements.every(item => item.isTypeOnly));
      if (!typesOnly && ts.isStringLiteral(node.moduleSpecifier)) imports.push(node.moduleSpecifier.text);
    } else if (ts.isExportDeclaration(node) && !node.isTypeOnly && node.moduleSpecifier
      && ts.isStringLiteral(node.moduleSpecifier)) {
      const names = node.exportClause;
      if (!names || !ts.isNamedExports(names) || names.elements.some(item => !item.isTypeOnly)) imports.push(node.moduleSpecifier.text);
    } else if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword
      && node.arguments.length >= 1 && ts.isStringLiteralLike(node.arguments[0])) {
      imports.push(node.arguments[0].text);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  return imports;
}
function dependencyViolations(entry, forbidden, sourceRoot = root) {
  const visited = new Set();
  const violations = [];
  function visit(file, chain) {
    if (visited.has(file)) return;
    visited.add(file);
    const name = relative(sourceRoot, file).replaceAll('\\', '/');
    const path = [...chain, name];
    if (forbidden.some(prefix => name.startsWith(prefix))) {
      violations.push(path.join(' -> '));
      return;
    }
    for (const specifier of runtimeImports(file)) {
      const base = specifier.startsWith('@/') ? resolve(sourceRoot, specifier.slice(2))
        : specifier.startsWith('.') ? resolve(dirname(file), specifier) : null;
      if (!base) continue;
      if (/\.(css|svg|png|json)$/.test(specifier)) continue;
      const dependency = ts.resolveModuleName(base, file, {
        moduleResolution: ts.ModuleResolutionKind.Bundler, allowJs: true,
        jsx: ts.JsxEmit.ReactJSX,
      }, ts.sys).resolvedModule?.resolvedFileName;
      assert.ok(dependency, `Unresolved local runtime import: ${file} -> ${specifier}`);
      visit(dependency, path);
    }
  }
  visit(resolve(sourceRoot, entry), []);
  return violations;
}
test('graph root has no transitive runtime dependency on flight or route state', () => {
  assert.deepEqual(dependencyViolations('app/GraphWorkspace.tsx', [
    'state/flights/', 'state/routes/', 'features/flights/', 'features/routes/',
    'state/workbench/useNavigationStore.ts',
    'state/map/useMapLayerStore.ts', 'state/map/useObservationStore.ts',
  ]), []);
});
test('flight root has no transitive runtime dependency on graph editing state or controllers', () => {
  assert.deepEqual(dependencyViolations('app/FlightWorkspace.tsx', [
    'state/editor/', 'features/graph-editor/',
  ]), []);
});
test('shared map renderer does not subscribe indirectly to workflow state', () => {
  assert.deepEqual(dependencyViolations('app/MapWorkspacePane.tsx', [
    'state/editor/', 'state/flights/', 'state/routes/', 'features/graph-editor/', 'features/flights/', 'features/routes/',
    'state/map/useMapLayerStore.ts', 'state/map/useObservationStore.ts',
  ]), []);
});
test('graph command paths and workflow layout return types enforce their boundaries', () => {
  const config = ts.readConfigFile(fileURLToPath(new URL('../tsconfig.json', import.meta.url)), ts.sys.readFile);
  assert.equal(config.error, undefined);
  const parsed = ts.parseJsonConfigFileContent(config.config, ts.sys, dirname(root));
  const program = ts.createProgram([...parsed.fileNames,
    fileURLToPath(new URL('./types/workflow-boundaries.ts', import.meta.url))], parsed.options);
  const diagnostics = ts.getPreEmitDiagnostics(program);
  assert.equal(diagnostics.length, 0, ts.formatDiagnosticsWithColorAndContext(diagnostics, {
    getCanonicalFileName: name => name, getCurrentDirectory: () => dirname(root), getNewLine: () => '\n',
  }));
});

test('dependency scanner follows template imports, JS suffixes, reexports and JS intermediates', () => {
  const fixture = mkdtempSync(resolve(tmpdir(), 'workflow-dependencies-'));
  try {
    mkdirSync(resolve(fixture, 'forbidden'));
    writeFileSync(resolve(fixture, 'entry.ts'), 'import(`./middle.js`);');
    writeFileSync(resolve(fixture, 'middle.ts'), "export { value } from './bridge.mjs';");
    writeFileSync(resolve(fixture, 'bridge.mjs'), "export { value } from './forbidden/store.js';");
    writeFileSync(resolve(fixture, 'forbidden/store.ts'), 'export const value = 1;');
    assert.equal(dependencyViolations('entry.ts', ['forbidden/'], fixture).length, 1);
    for (const expression of ["import('./middle.js', {})", 'import(`./middle.js`, {})']) {
      writeFileSync(resolve(fixture, 'entry.ts'), expression);
      assert.equal(dependencyViolations('entry.ts', ['forbidden/'], fixture).length, 1);
    }
    writeFileSync(resolve(fixture, 'entry.ts'), "import './missing.js';");
    assert.throws(() => dependencyViolations('entry.ts', [], fixture), /Unresolved local runtime import/);
    writeFileSync(resolve(fixture, 'entry.ts'), "import type { value } from './forbidden/store.js';");
    assert.deepEqual(dependencyViolations('entry.ts', ['forbidden/'], fixture), []);
  } finally {
    rmSync(fixture, { recursive: true, force: true });
  }
});
