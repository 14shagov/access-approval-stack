import { readFileSync, realpathSync } from 'node:fs';
import { relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const variant = process.env.RFA_BROWSER_STAND ?? 'clean';
const variants = {
  red: { project: 'rfa-browser-red', ports: ['19080', '19443', '19444'] },
  clean: { project: 'rfa-clean', ports: ['29080', '29443', '29444'] },
};
if (!Object.hasOwn(variants, variant)) throw new Error('RFA_BROWSER_STAND: укажите red или clean');

const { project, ports } = variants[variant];
const local = new URL(`../../.cache/browser-${variant}/`, import.meta.url);
export const stand = {
  variant,
  project,
  ports,
  image: `rfa/erpnext-browser:v16.60.0-${variant}`,
  siteName: `erp-browser-${variant}.local`,
  site: fileURLToPath(new URL('site/', local)),
  origin: `https://localhost:${ports[1]}`,
  results: fileURLToPath(new URL('playwright-results/', local)),
  screenshots: fileURLToPath(new URL('screenshots/', local)),
};

const isolationError = () => new Error('Браузерная приёмка разрешена только на изолированном стенде');

function readStandFile(name) {
  const path = fileURLToPath(new URL(`site/${name}`, local));
  if (relative(path, realpathSync(path)) !== '') throw isolationError();
  return readFileSync(path, 'utf8');
}

export function credentials() {
  if (readStandFile('.browser-stand').trim() !== project) throw isolationError();
  const env = Object.fromEntries(readStandFile('.env')
    .split(/\r?\n/).filter(line => /^[A-Z_][A-Z0-9_]*=/.test(line))
    .map(line => [line.slice(0, line.indexOf('=')), line.slice(line.indexOf('=') + 1)]));
  if (env.COMPOSE_PROJECT_NAME !== project || env.STACK_MODE !== 'local' || env.TLS_MODE !== 'internal'
      || env.ERPNEXT_SITE_NAME !== stand.siteName
      || [env.LOCAL_HTTP_PORT, env.LOCAL_HTTPS_PORT, env.LOCAL_AP_HTTPS_PORT].join() !== ports.join()
      || `${env.CUSTOM_IMAGE}:${env.CUSTOM_TAG}` !== stand.image || env.TELEGRAM_BOT_TOKEN
      || env.TELEGRAM_API_BASE !== 'http://telegram.invalid') {
    throw isolationError();
  }
  return env;
}
