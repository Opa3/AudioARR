/**
 * The installed app (AP-172): the app shell from the cache, so it opens fast and also without
 * a connection, and covers from a cache of their own, so rows of covers load at once the second
 * time. The API is never cached: what AudioARR says is always current.
 */

/** Requests the worker answers, and how. */
export type Strategy = 'shell' | 'page' | 'cover' | null;

export interface Paths {
	/** `base` of the app ('' at the root). */
	base: string;
	/** Files of this version: the build output and the static files. */
	assets: ReadonlySet<string>;
}

export const MAX_COVERS = 300;

export function strategy(request: Request, origin: string, paths: Paths): Strategy {
	if (request.method !== 'GET') return null;
	const url = new URL(request.url);
	if (url.origin !== origin) return request.destination === 'image' ? 'cover' : null;
	const path = url.pathname;
	if (path.startsWith(`${paths.base}/api/`) || path === `${paths.base}/healthz`) return null;
	if (paths.assets.has(path)) return 'shell';
	if (request.mode === 'navigate') return 'page';
	return null;
}

/** Oldest entries to drop so that at most `max` stay (keys come in insertion order). */
export function overflow<T>(keys: readonly T[], max: number): T[] {
	return keys.length > max ? keys.slice(0, keys.length - max) : [];
}

interface CacheNames {
	shell: string;
	covers: string;
}

export function cacheNames(version: string): CacheNames {
	return { shell: `shell-${version}`, covers: 'covers-1' };
}

export function installCache(
	worker: ServiceWorkerGlobalScope,
	{ base, version, files }: { base: string; version: string; files: readonly string[] }
): void {
	const names = cacheNames(version);
	const fallback = `${base}/index.html`;
	const paths: Paths = { base, assets: new Set(files) };

	worker.addEventListener('install', (event) => {
		event.waitUntil(caches.open(names.shell).then((cache) => cache.addAll([...files, fallback])));
	});

	worker.addEventListener('activate', (event) => {
		event.waitUntil(
			caches
				.keys()
				.then((keys) =>
					Promise.all(
						keys
							.filter((key) => key.startsWith('shell-') && key !== names.shell)
							.map((key) => caches.delete(key))
					)
				)
		);
	});

	worker.addEventListener('fetch', (event) => {
		const how = strategy(event.request, worker.location.origin, paths);
		if (how === 'shell') event.respondWith(fromShell(names.shell, event.request));
		else if (how === 'page') event.respondWith(page(names.shell, event.request, fallback));
		else if (how === 'cover') event.respondWith(cover(names.covers, event.request));
	});
}

async function fromShell(name: string, request: Request): Promise<Response> {
	const cached = await caches.match(request, { cacheName: name });
	return cached ?? fetch(request);
}

/** Pages from the network; without one the app shell, which loads the rest itself. */
async function page(name: string, request: Request, fallback: string): Promise<Response> {
	try {
		return await fetch(request);
	} catch (error) {
		const shell = await caches.match(fallback, { cacheName: name });
		if (shell) return shell;
		throw error;
	}
}

/**
 * Covers from the cache, else from the network into the cache. Asked for with CORS, so that
 * the cache holds real images and not opaque answers, which browsers count as megabytes each.
 * A host that does not allow that gets the plain request, uncached.
 */
async function cover(name: string, request: Request): Promise<Response> {
	const cache = await caches.open(name);
	const cached = await cache.match(request.url);
	if (cached) return cached;
	let response: Response;
	try {
		response = await fetch(request.url, {
			mode: 'cors',
			credentials: 'omit',
			referrerPolicy: 'no-referrer'
		});
	} catch {
		return fetch(request);
	}
	if (response.ok) {
		await cache.put(request.url, response.clone());
		const drop = overflow(await cache.keys(), MAX_COVERS);
		await Promise.all(drop.map((key) => cache.delete(key)));
	}
	return response;
}
