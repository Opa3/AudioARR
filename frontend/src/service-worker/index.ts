/**
 * The service worker of the web UI. Push messages (AP-192) are in `push.ts`, the app shell and
 * the cover cache of the installable app (AP-172) in `cache.ts`.
 */
import { version } from '$app/env';
import { assets, immutable } from '$app/manifest';
import { self } from '$app/service-worker';
import { installCache } from './cache';
import { installPush } from './push';

/** The worker lives at `<base>/service-worker.js`; the manifest's paths are relative to that. */
const root = new URL('./', self.location.href).pathname;

installPush(self);
installCache(self, {
	base: root.slice(0, -1),
	version,
	files: [...immutable, ...assets].map(({ path }) => root + path)
});
