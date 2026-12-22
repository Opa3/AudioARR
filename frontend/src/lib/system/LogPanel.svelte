<script lang="ts">
	import { problemOf } from '#lib/api/problems.ts';
	import { listLogs, type LogLevel, type LogLine } from '#lib/api/system.ts';
	import { formatDateTime } from '#lib/format.ts';
	import { i18n, t, type MessageKey } from '#lib/i18n/index.svelte.ts';

	/** Lines kept on the page; older ones drop off while following. */
	const KEEP = 500;
	const levels = [
		{ value: 'ERROR', label: 'system.logs.level.error' },
		{ value: 'WARNING', label: 'system.logs.level.warning' },
		{ value: 'INFO', label: 'system.logs.level.info' },
		{ value: 'DEBUG', label: 'system.logs.level.debug' }
	] as const satisfies readonly { value: LogLevel; label: MessageKey }[];

	let level = $state<LogLevel>('INFO');
	let follow = $state(true);
	let lines = $state<LogLine[] | null>(null);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			lines = await listLogs({ level, limit: KEEP });
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadNewer(): Promise<void> {
		if (!lines) return;
		try {
			const after = lines.at(-1)?.id ?? 0;
			const newer = await listLogs({ level, after, limit: KEEP });
			if (newer.length > 0) lines = [...lines, ...newer].slice(-KEEP);
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	$effect(() => {
		void level;
		lines = null;
		void load();
	});

	$effect(() => {
		if (!follow) return;
		const timer = setInterval(loadNewer, 5_000);
		return () => clearInterval(timer);
	});

	const levelTone: Record<string, string> = {
		CRITICAL: 'text-danger',
		ERROR: 'text-danger',
		WARNING: 'text-warn',
		INFO: 'text-fg-muted',
		DEBUG: 'text-fg-muted'
	};

	// Newest first: what just happened is at the top.
	const newestFirst = $derived(lines ? [...lines].reverse() : null);
</script>

<section
	id="logs"
	class="scroll-mt-4 rounded-lg border border-border bg-surface-raised"
	aria-labelledby="logs-title"
>
	<header
		class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3"
	>
		<div>
			<h2 id="logs-title" class="font-semibold">{t('system.logs')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('system.logs.help')}</p>
		</div>
		<div class="flex flex-wrap items-center gap-3 text-sm">
			<label class="flex items-center gap-2 text-fg-muted">
				{t('system.logs.minLevel')}
				<select
					bind:value={level}
					class="rounded-md border border-border bg-surface px-2 py-1 text-sm text-fg"
				>
					{#each levels as choice (choice.value)}
						<option value={choice.value}>{t(choice.label)}</option>
					{/each}
				</select>
			</label>
			<label class="flex items-center gap-2 text-fg-muted">
				<input type="checkbox" bind:checked={follow} class="size-4 accent-accent" />
				{t('system.logs.follow')}
			</label>
		</div>
	</header>

	{#if problem}
		<p class="px-4 py-6 text-danger" role="alert">{problem}</p>
	{:else if newestFirst === null}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else if newestFirst.length === 0}
		<p class="px-4 py-6 text-fg-muted">{t('system.logs.empty')}</p>
	{:else}
		<ol class="max-h-[32rem] divide-y divide-border overflow-y-auto font-mono text-xs">
			{#each newestFirst as line (line.id)}
				<li class="grid gap-0.5 px-4 py-1.5">
					<div class="flex flex-wrap gap-x-3">
						<time class="text-fg-muted" datetime={line.time}>
							{formatDateTime(line.time, i18n.locale)}
						</time>
						<span class={['w-16 font-semibold', levelTone[line.level] ?? 'text-fg-muted']}>
							{line.level}
						</span>
						<span class="text-fg-muted">{line.logger}</span>
					</div>
					<p class="[overflow-wrap:anywhere] whitespace-pre-wrap">{line.message}</p>
					{#if line.exception}
						<details>
							<summary class="cursor-pointer text-fg-muted">{t('system.logs.exception')}</summary>
							<pre class="overflow-x-auto pt-1 whitespace-pre">{line.exception}</pre>
						</details>
					{/if}
				</li>
			{/each}
		</ol>
	{/if}
</section>
