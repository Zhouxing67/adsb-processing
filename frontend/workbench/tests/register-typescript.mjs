import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// Match Vite's source alias and TypeScript extension resolution for Node unit tests.
registerHooks({
  resolve(specifier, context, nextResolve) {
    let url;
    if (specifier.startsWith('@/')) url = new URL(`../src/${specifier.slice(2)}`, import.meta.url);
    else if (specifier.startsWith('.') && context.parentURL) url = new URL(specifier, context.parentURL);
    if (url && existsSync(fileURLToPath(`${url.href}.ts`))) {
      return nextResolve(`${url.href}.ts`, context);
    }
    return nextResolve(specifier, context);
  },
});
