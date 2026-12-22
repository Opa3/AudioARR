<script lang="ts">
	import { t } from '#lib/i18n/index.svelte.ts';

	let {
		id,
		label,
		help,
		isSet,
		value = $bindable(''),
		removed = $bindable(false),
		error
	}: {
		id: string;
		label: string;
		help?: string;
		/** Whether a value is stored. The stored value itself never reaches the browser. */
		isSet: boolean;
		value?: string;
		removed?: boolean;
		error?: string;
	} = $props();
</script>

<div class="grid gap-1">
	<div class="flex flex-wrap items-center gap-2">
		<label for={id} class="text-sm font-medium">{label}</label>
		<span
			class={[
				'rounded-full px-2 py-0.5 text-xs',
				isSet && !removed ? 'bg-accent-soft text-fg' : 'bg-surface-sunken text-fg-muted'
			]}
		>
			{isSet ? t('settings.secret.set') : t('settings.secret.notSet')}
		</span>
	</div>
	<div class="flex gap-2">
		<input
			{id}
			type="password"
			bind:value
			disabled={removed}
			autocomplete="new-password"
			spellcheck="false"
			placeholder={isSet ? t('settings.secret.keep') : ''}
			aria-invalid={error ? 'true' : undefined}
			aria-describedby={help || error ? `${id}-hint` : undefined}
			class={[
				'min-w-0 flex-1 rounded-md border bg-surface px-3 py-1.5 font-mono text-sm placeholder:font-sans disabled:opacity-50',
				error ? 'border-danger' : 'border-border'
			]}
		/>
		{#if isSet}
			<button
				type="button"
				onclick={() => {
					removed = !removed;
					if (removed) value = '';
				}}
				class="rounded-md border border-border px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
			>
				{removed ? t('settings.secret.keepStored') : t('settings.secret.remove')}
			</button>
		{/if}
	</div>
	<div id={`${id}-hint`} class="grid gap-0.5 text-sm">
		{#if removed}
			<p class="text-warn">{t('settings.secret.willRemove')}</p>
		{/if}
		{#if error}
			<p class="text-danger">{error}</p>
		{/if}
		{#if help}
			<p class="text-fg-muted">{help}</p>
		{/if}
	</div>
</div>
