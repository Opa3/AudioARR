<script lang="ts">
	import { listDeliveries, type Delivery } from '#lib/api/notifications.ts';
	import { problemOf } from '#lib/api/problems.ts';
	import { formatDateTime, formatRelative } from '#lib/format.ts';
	import { i18n, t } from '#lib/i18n/index.svelte.ts';
	import { onMount } from 'svelte';

	let { limit = 20 }: { limit?: number } = $props();

	let deliveries = $state<Delivery[] | null>(null);
	let problem = $state<string | null>(null);

	async function load(): Promise<void> {
		try {
			deliveries = await listDeliveries({ limit });
			problem = null;
		} catch (cause) {
			problem = problemOf(cause).message ?? t('error.network');
		}
	}

	onMount(load);

	const channelName: Record<Delivery['channel'], string> = {
		email: 'E-Mail',
		matrix: 'Matrix',
		ntfy: 'ntfy',
		webhook: 'Webhook',
		push: 'Push',
		hermes: 'Hermes'
	};

	function recipientOf(delivery: Delivery): string {
		if (delivery.recipient === 'admins') return t('notifications.toAdmins');
		if (delivery.channel === 'hermes') return t('notifications.toAgent');
		return delivery.channel === 'push' ? delivery.recipient.split(':')[0] : delivery.recipient;
	}
</script>

<section
	class="rounded-lg border border-border bg-surface-raised"
	aria-labelledby="deliveries-title"
>
	<header class="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
		<div>
			<h2 id="deliveries-title" class="font-semibold">{t('notifications.log.title')}</h2>
			<p class="mt-0.5 text-sm text-fg-muted">{t('notifications.log.description')}</p>
		</div>
		<button
			type="button"
			onclick={load}
			class="rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-sunken"
		>
			{t('notifications.log.reload')}
		</button>
	</header>

	{#if problem}
		<p class="px-4 py-6 text-danger" role="alert">{problem}</p>
	{:else if deliveries === null}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else if deliveries.length === 0}
		<p class="px-4 py-6 text-fg-muted">{t('notifications.log.empty')}</p>
	{:else}
		<ul class="divide-y divide-border">
			{#each deliveries as delivery (delivery.id)}
				<li class="grid gap-0.5 px-4 py-2 text-sm">
					<div class="flex flex-wrap items-baseline gap-x-2">
						<span
							class={[
								'font-medium',
								delivery.status === 'sent' && 'text-ok',
								delivery.status === 'failed' && 'text-danger',
								delivery.status === 'gone' && 'text-fg-muted'
							]}
						>
							{delivery.status === 'sent'
								? t('notifications.log.sent')
								: delivery.status === 'gone'
									? t('notifications.log.gone')
									: t('notifications.log.failed')}
						</span>
						<span>{delivery.title}</span>
						<span class="text-fg-muted">
							{channelName[delivery.channel] ?? delivery.channel} · {recipientOf(delivery)}
						</span>
						<time
							class="ml-auto text-fg-muted"
							datetime={delivery.updated_at}
							title={formatDateTime(delivery.updated_at, i18n.locale)}
						>
							{formatRelative(delivery.updated_at, i18n.locale)}
						</time>
					</div>
					{#if delivery.error}
						<p class="text-danger">
							{delivery.error}
							{#if delivery.attempts > 1}
								<span class="text-fg-muted"
									>({t('notifications.log.attempts', { count: delivery.attempts })})</span
								>
							{/if}
						</p>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
