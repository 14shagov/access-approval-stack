import { readFileSync, realpathSync } from 'node:fs';
import { isAbsolute, relative, sep } from 'node:path';
import { credentials, stand } from './stand.js';

credentials();
let compose;
try {
  compose = JSON.parse(readFileSync(0, 'utf8'));
} catch {
  throw new Error('Изолированный Compose: не удалось прочитать конфигурацию');
}
const must = (condition, reason) => {
  if (!condition) throw new Error(`Изолированный Compose: ${reason}`);
};
must(compose.name === stand.project, 'неверное имя проекта');
must(compose.services?.backend?.image === stand.image, 'неверный образ backend');
const prefix = `${stand.project}_`;
for (const options of [...Object.values(compose.volumes ?? {}), ...Object.values(compose.networks ?? {})]) {
  must(options.name?.startsWith(prefix) && !options.external, 'внешний или общий том/сеть');
}
const actualPorts = [];
for (const [name, service] of Object.entries(compose.services)) {
  must(!service.container_name && !service.network_mode, `лишний container_name/network_mode у ${name}`);
  for (const port of service.ports ?? []) {
    must(port.host_ip === '127.0.0.1', `нелокальный порт у ${name}`);
    actualPorts.push(String(port.published));
  }
  for (const volume of service.volumes ?? []) {
    if (volume.type !== 'bind') continue;
    must(typeof volume.source === 'string' && isAbsolute(volume.source), `неверный путь bind у ${name}`);
    const outside = source => source === '..' || source.startsWith(`..${sep}`) || isAbsolute(source);
    must(!outside(relative(stand.site, volume.source))
      && !outside(relative(stand.site, realpathSync(volume.source))), `bind вне тестовой копии у ${name}`);
  }
}
must(actualPorts.sort().join() === stand.ports.join(), 'порты не совпадают с тестовыми');
console.log(`Compose проверен: ${stand.project}, ${stand.image}, ${stand.ports.join('/')}`);
