<script lang="ts">
	import {
		getAiCall,
		getAiUsage,
		listAiCalls,
		type AiCall,
		type AiCallDetail,
		type AiCallStatus,
		type AiUsage
	} from '#lib/api/ai.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import type { MessageKey } from '#lib/i18n/translate.ts';
	import { onMount } from 'svelte';

	const PAGE = 20;

	const STATUS: Record<AiCallStatus, MessageKey> = {
		ok: 'ai.status.ok',
		invalid: 'ai.status.invalid',
		refused: 'ai.status.refused',
		truncated: 'ai.status.truncated',
		error: 'ai.status.error',
		limit: 'ai.status.limit'
	};
	const FEATURES: Record<string, MessageKey> = {
		release_match: 'ai.feature.releaseMatch',
		metadata: 'ai.feature.metadata',
		wish_intent: 'ai.feature.wishIntent',
		other_language: 'ai.feature.otherLanguage'
	};

	let usage = $state<AiUsage | null>(null);
	let calls = $state<AiCall[]>([]);
	let more = $state(false);
	let problem = $state<string | null>(null);
	let open = $state<number | null>(null);
	let detail = $state<AiCallDetail | null>(null);

	async function load(): Promise<void> {
		try {
			const [current, first] = await Promise.all([getAiUsage(), listAiCalls(undefined, PAGE)]);
			usage = current;
			calls = first;
			more = first.length === PAGE;
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function loadMore(): Promise<void> {
		const last = calls.at(-1);
		if (!last) return;
		try {
			const next = await listAiCalls(last.id, PAGE);
			calls = [...calls, ...next];
			more = next.length === PAGE;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	async function toggle(call: AiCall): Promise<void> {
		if (open === call.id) {
			open = null;
			detail = null;
			return;
		}
		open = call.id;
		detail = null;
		try {
			detail = await getAiCall(call.id);
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(load);

	const number = (value: number) => new Intl.NumberFormat(i18n.locale).format(value);
	const dollars = (value: number) =>
		new Intl.NumberFormat(i18n.locale, {
			style: 'currency',
			currency: 'USD',
			maximumFractionDigits: value < 1 ? 3 : 2
		}).format(value);

	function limitText(used: string, limit: string | null): string {
		return limit === null ? `${used} (${t('ai.usage.noLimit')})` : `${used} / ${limit}`;
	}
</script>

<section class="rounded-lg border border-border bg-surface-raised" aria-labelledby="ai-usage-title">
	<header class="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
		<div>
			<h2 id="ai-usage-title" class="font-semibold">{t('ai.usage.title')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('ai.usage.description')}</p>
		</div>
		<button
			type="button"
			onclick={load}
			class="shrink-0 rounded-md border border-border px-2.5 py-1 text-sm hover:bg-surface-sunken"
		>
			{t('ai.usage.refresh')}
		</button>
	</header>

	{#if problem}
		<p class="px-4 py-3 text-sm text-danger" role="alert">{problem}</p>
	{/if}

	{#if usage}
		<dl class="grid gap-3 px-4 py-3 sm:grid-cols-3">
			<div>
				<dt class="text-sm text-fg-muted">{t('ai.usage.tokens24h')}</dt>
				<dd class="font-medium">
					{limitText(
						number(usage.tokens_24h),
						usage.max_tokens_per_day === null ? null : number(usage.max_tokens_per_day)
					)}
				</dd>
			</div>
			<div>
				<dt class="text-sm text-fg-muted">{t('ai.usage.costMonth')}</dt>
				<dd class="font-medium">
					{limitText(
						dollars(usage.cost_month_usd),
						usage.max_cost_per_month_usd === null ? null : dollars(usage.max_cost_per_month_usd)
					)}
				</dd>
			</div>
			<div>
				<dt class="text-sm text-fg-muted">{t('ai.usage.calls24h')}</dt>
				<dd class="font-medium">{number(usage.calls_24h)}</dd>
			</div>
		</dl>
	{/if}

	{#if usage && calls.length === 0}
		<p class="border-t border-border px-4 py-3 text-sm text-fg-muted">{t('ai.usage.empty')}</p>
	{:else if calls.length > 0}
		<ul class="divide-y divide-border border-t border-border">
			{#each calls as call (call.id)}
				<li class="px-4 py-2">
					<button
						type="button"
						onclick={() => toggle(call)}
						aria-expanded={open === call.id}
						class="grid w-full gap-0.5 text-left sm:grid-cols-[10rem_1fr_auto] sm:items-baseline sm:gap-3"
					>
						<span class="text-sm text-fg-muted">{formatDateTime(call.created_at, i18n.locale)}</span
						>
						<span class="min-w-0 text-sm">
							<span class="font-medium">
								{FEATURES[call.feature] ? t(FEATURES[call.feature]) : call.feature}
							</span>
							<span class="text-fg-muted"> · {call.model}</span>
							{#if call.error}
								<span class="block truncate text-danger">{call.error}</span>
							{/if}
						</span>
						<span class="flex gap-2 text-sm whitespace-nowrap">
							<span class={call.status === 'ok' ? 'text-ok' : 'text-warn'}>
								{t(STATUS[call.status] ?? 'ai.status.error')}
							</span>
							<span class="text-fg-muted">
								{t('ai.calls.tokens', { count: number(call.input_tokens + call.output_tokens) })}
							</span>
							{#if call.cost_usd !== null}
								<span class="text-fg-muted">{dollars(call.cost_usd)}</span>
							{/if}
						</span>
					</button>
					{#if open === call.id}
						{#if detail}
							<div class="mt-2 grid gap-2">
								<div>
									<h3 class="text-sm font-semibold">{t('ai.calls.prompt')}</h3>
									<pre
										class="mt-1 max-h-72 overflow-auto rounded bg-surface-sunken p-2 text-xs whitespace-pre-wrap">{detail.prompt}</pre>
								</div>
								<div>
									<h3 class="text-sm font-semibold">{t('ai.calls.response')}</h3>
									<pre
										class="mt-1 max-h-72 overflow-auto rounded bg-surface-sunken p-2 text-xs whitespace-pre-wrap">{detail.response ||
											'–'}</pre>
								</div>
							</div>
						{:else}
							<p class="mt-2 text-sm text-fg-muted">{t('common.loading')}</p>
						{/if}
					{/if}
				</li>
			{/each}
		</ul>
		{#if more}
			<div class="border-t border-border px-4 py-2">
				<button type="button" onclick={loadMore} class="text-sm link">
					{t('ai.calls.more')}
				</button>
			</div>
		{/if}
	{/if}
</section>
