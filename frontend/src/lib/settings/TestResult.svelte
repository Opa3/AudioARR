<script lang="ts">
	import type { ConnectionCheck } from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { CircleAlert, CircleCheck } from '@lucide/svelte';

	let {
		check,
		labelOf
	}: {
		check: ConnectionCheck;
		/** Label of a settings field, to name what is missing. */
		labelOf: (name: string) => string;
	} = $props();
</script>

<div
	role={check.ok ? 'status' : 'alert'}
	class={[
		'flex gap-2 rounded-md border px-3 py-2 text-sm',
		check.ok ? 'border-ok text-ok' : 'border-danger text-danger'
	]}
>
	{#if check.ok}
		<CircleCheck class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
	{:else}
		<CircleAlert class="mt-0.5 size-4 shrink-0" aria-hidden="true" />
	{/if}
	<div class="grid gap-0.5">
		<p class="font-medium">
			{check.ok ? t('settings.test.ok') : t('settings.test.failed')}
			{#if check.version}
				<span class="font-normal text-fg-muted"
					>· {t('settings.test.version', { version: check.version })}</span
				>
			{/if}
		</p>
		{#if check.missing.length > 0}
			<p class="text-fg">
				{t('settings.test.missing', { fields: check.missing.map(labelOf).join(', ') })}
			</p>
		{:else if check.message}
			<p class="text-fg">{check.message}</p>
		{/if}
	</div>
</div>
