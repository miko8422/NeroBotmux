import { access } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';

/** Resolve the NodeNext .js specifiers used by TypeScript source to .ts while
 * Node's built-in strip-types runtime executes the foundation directly. */
export async function resolve(specifier, context, nextResolve) {
  if (specifier.endsWith('.js') && context.parentURL?.includes('/src/foundation/')) {
    const candidate = fileURLToPath(new URL(specifier.replace(/\.js$/, '.ts'), context.parentURL));
    try {
      await access(candidate);
      return { url: pathToFileURL(candidate).href, shortCircuit: true };
    } catch {
      // Let Node report the original resolution error when the source is absent.
    }
  }
  return nextResolve(specifier, context);
}

