import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import ts from 'typescript';

export const DESIGN_RULES = {
  DS001: 'Inline IconActionButton geometry belongs to the public primitive',
  DS002: 'Pressed icon actions must declare active',
  DS003: 'StatusBadge appearance belongs to the public primitive',
  DS004: 'Tables must declare actionSlots (use 0 when there are no actions)',
  DS005: 'PopoverContent must use its padding and surface contract',
};

/** Inspect semantic roles only; unrelated layout utilities remain available. */
export function inspectDesignSource(text, file) {
  const tree = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const violations = [];
  const names = new Map();
  const namespaces = new Set();
  for (const statement of tree.statements) {
    if (!ts.isImportDeclaration(statement)) continue;
    const bindings = statement.importClause?.namedBindings;
    if (bindings && ts.isNamedImports(bindings)) {
      for (const binding of bindings.elements) names.set(binding.name.text, (binding.propertyName ?? binding.name).text);
    } else if (bindings && ts.isNamespaceImport(bindings) && statement.moduleSpecifier.getText(tree).includes('/ui/')) {
      namespaces.add(bindings.name.text);
    }
  }
  function visit(node) {
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText(tree);
      const parts = tag.split('.');
      const name = names.get(tag) ?? (parts.length === 2 && namespaces.has(parts[0]) ? parts[1] : tag);
      const attributes = new Map(node.attributes.properties.filter(ts.isJsxAttribute)
        .map(attribute => [attribute.name.getText(tree), attribute]));
      const classes = attributes.get('className')?.initializer?.getText(tree) ?? '';
      const fail = rule => violations.push({ rule, file, line: tree.getLineAndCharacterOfPosition(node.getStart(tree)).line + 1,
        source: node.getText(tree), message: DESIGN_RULES[rule] });
      const style = attributes.get('style')?.initializer?.getText(tree) ?? '';
      const inline = attributes.get('inline');
      const isInline = inline && inline.initializer?.getText(tree) !== '{false}';
      if (name === 'IconActionButton' && isInline && (/(?:\b[hw]-(?:\d|\[)|\bsize-(?:\d|\[)|\bp[xy]?-(?:\d|\[))/.test(classes) || /\b(?:width|height|padding|paddingInline|paddingBlock)\s*:/.test(style))) fail('DS001');
      if (name === 'IconActionButton' && attributes.has('aria-pressed') && !attributes.has('active')) fail('DS002');
      if (name === 'StatusBadge' && (/(?:\b(?:min-|max-)?[hw]-|\btext-|\bfont-|\bbg-|\bborder-|\bshadow-|\brounded-|\bp[xy]?-)/.test(classes) || /\b(?:color|background|fontSize|fontWeight|borderRadius|height|padding)\s*:/.test(style))) fail('DS003');
      if (name === 'Table' && !attributes.has('actionSlots')) fail('DS004');
      if (name === 'PopoverContent' && /(?:\bp[xy]?-(?:\d|\[)|\brounded-|\bshadow-)/.test(classes)) fail('DS005');
    }
    ts.forEachChild(node, visit);
  }
  visit(tree);
  return violations;
}

/** Exceptions are exact, temporary, and fail closed when stale or ambiguous. */
export function applyDesignExceptions(violations, registry, today = new Date().toISOString().slice(0, 10)) {
  const errors = [];
  const waived = new Set();
  const ids = new Set();
  if (!registry || registry.version !== 1 || !Array.isArray(registry.exceptions)) {
    return { violations, errors: ['Exception registry requires version 1 and an exceptions array'] };
  }
  for (const entry of registry.exceptions) {
    if (!entry || typeof entry !== 'object') { errors.push('Exception must be an object'); continue; }
    const required = ['id', 'rule', 'file', 'anchor', 'reason', 'owner', 'createdOn', 'expiresOn', 'removalCondition'];
    if (required.some(key => typeof entry[key] !== 'string' || !entry[key].trim())) {
      errors.push(`Incomplete exception: ${entry.id ?? '(missing id)'}`); continue;
    }
    if (ids.has(entry.id)) errors.push(`Duplicate exception id: ${entry.id}`);
    ids.add(entry.id);
    if (!Object.hasOwn(DESIGN_RULES, entry.rule)) errors.push(`${entry.id}: unknown rule`);
    if (!/^src\/(?:app|features)\/.+\.tsx$/.test(entry.file) && entry.file !== 'src/components/ui/inspection-stepper.tsx') errors.push(`${entry.id}: file is outside checked views`);
    if (/[?*\\]|(?:^|\/)\.\.(?:\/|$)/.test(entry.file)) errors.push(`${entry.id}: file must be an exact relative path`);
    const dates = [entry.createdOn, entry.expiresOn];
    const validDates = dates.every(date => /^\d{4}-\d{2}-\d{2}$/.test(date)
      && Number.isFinite(Date.parse(date)) && new Date(date).toISOString().slice(0, 10) === date);
    if (!validDates) { errors.push(`${entry.id}: invalid dates`); continue; }
    const duration = (Date.parse(entry.expiresOn) - Date.parse(entry.createdOn)) / 86400000;
    if (entry.createdOn > today || duration <= 0 || duration > 90) errors.push(`${entry.id}: exception must last 1–90 days and start no later than today`);
    if (entry.expiresOn <= today) errors.push(`${entry.id}: exception expired on ${entry.expiresOn}`);
    const matches = violations.filter(violation => violation.rule === entry.rule && violation.file === entry.file && violation.source.includes(entry.anchor));
    if (matches.length !== 1) errors.push(`${entry.id}: expected exactly one violation, found ${matches.length}; remove stale exceptions or narrow the anchor`);
    else if (waived.has(matches[0])) errors.push(`${entry.id}: violation already waived by another exception`);
    else waived.add(matches[0]);
  }
  return { violations: violations.filter(violation => !waived.has(violation)), errors };
}

function sourceFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap(entry => {
    const url = new URL(entry.name + (entry.isDirectory() ? '/' : ''), directory);
    return entry.isDirectory() ? sourceFiles(url) : entry.name.endsWith('.tsx') ? [url] : [];
  });
}
export function checkDesignContracts(root = new URL('../', import.meta.url)) {
  const views = ['src/app/', 'src/features/'].flatMap(path => sourceFiles(new URL(path, root)));
  views.push(new URL('src/components/ui/inspection-stepper.tsx', root));
  const violations = views.flatMap(file => inspectDesignSource(readFileSync(file, 'utf8'), fileURLToPath(file).slice(fileURLToPath(root).length).replaceAll('\\', '/')));
  const registry = JSON.parse(readFileSync(new URL('design-exceptions.json', root), 'utf8'));
  return applyDesignExceptions(violations, registry);
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = checkDesignContracts();
  for (const violation of result.violations) console.error(`${violation.file}:${violation.line} ${violation.rule} ${violation.message}`);
  for (const error of result.errors) console.error(error);
  if (result.violations.length || result.errors.length) process.exitCode = 1;
  else console.log('Design contracts passed (including exception expiry and stale-entry checks).');
}
