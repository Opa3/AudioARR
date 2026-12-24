<script lang="ts">
	import { ApiError } from '#lib/api/client.ts';
	import {
		fieldErrors,
		getSection,
		testConnection,
		updateSection,
		type ConnectionCheck,
		type SectionChanges
	} from '#lib/api/settings.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { onMount, type Snippet } from 'svelte';
	import {
		asSaved,
		changesFrom,
		errorFor,
		extraFields,
		initialState,
		isTextKind,
		isVisible,
		localErrors,
		needsSecretAgain,
		offersTest,
		type FieldDef,
		type FormState,
		type Saved,
		type SectionDef
	} from './form';
	import IndexerField from './IndexerField.svelte';
	import LibraryField from './LibraryField.svelte';
	import ModelField from './ModelField.svelte';
	import PathMappingsField from './PathMappingsField.svelte';
	import SecretField from './SecretField.svelte';
	import TestResult from './TestResult.svelte';

	let {
		def,
		onsaved,
		children
	}: {
		def: SectionDef;
		/** Called with the section as it is after a save. */
		onsaved?: (saved: Saved) => void;
		/** More about the section, below its form. */
		children?: Snippet;
	} = $props();

	let saved = $state<Saved | null>(null);
	let form = $state<FormState>({
		text: {},
		numbers: {},
		flags: {},
		paths: {},
		lists: {},
		secrets: {},
		removed: {}
	});
	let loadError = $state<ApiError | null>(null);
	let errors = $state<Record<string, string>>({});
	let requestError = $state('');
	let saving = $state(false);
	let justSaved = $state(false);
	let testing = $state(false);
	let check = $state<ConnectionCheck | null>(null);
	let choicesRefresh = $state(0);

	const fields = $derived(saved ? [...def.fields, ...extraFields(saved, def.fields)] : []);
	const extras = $derived(fields.slice(def.fields.length));
	const changes = $derived(saved ? changesFrom(saved, form, fields) : {});
	const dirty = $derived(Object.keys(changes).length > 0);

	function apply(section: Saved): void {
		saved = section;
		form = initialState(section, [...def.fields, ...extraFields(section, def.fields)]);
		errors = {};
		requestError = '';
	}

	async function load(): Promise<void> {
		loadError = null;
		try {
			apply(asSaved(await getSection(def.section)));
		} catch (cause) {
			loadError = cause instanceof ApiError ? cause : new ApiError(null);
		}
	}

	onMount(load);

	function describe(cause: unknown): string {
		if (cause instanceof ApiError && cause.status !== null) {
			return cause.status === 422
				? t('settings.invalid')
				: t('error.http', { status: cause.status });
		}
		return t('error.network');
	}

	/** Plain copy of the changes, for sending (the form state is a reactive proxy). */
	function currentChanges(): SectionChanges {
		return $state.snapshot(changes) as SectionChanges;
	}

	/** Shows the checks the browser can do; true when the form may be sent. */
	function checkLocally(): boolean {
		const found = localErrors(form, fields, saved ?? {});
		errors = Object.fromEntries(
			Object.entries(found).map(([name, error]) => [name, t(error.key, error.params)])
		);
		requestError = Object.keys(found).length > 0 ? t('settings.invalid') : '';
		return Object.keys(found).length === 0;
	}

	async function save(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (!dirty || saving || !checkLocally()) return;
		saving = true;
		justSaved = false;
		try {
			apply(asSaved(await updateSection(def.section, currentChanges())));
			justSaved = true;
			check = null;
			if (saved) onsaved?.(saved);
		} catch (cause) {
			errors = fieldErrors(cause);
			requestError = describe(cause);
		} finally {
			saving = false;
		}
	}

	async function runTest(): Promise<void> {
		if (!def.test || !testOffered || testing) return;
		check = null;
		if (!checkLocally()) return;
		testing = true;
		try {
			check = await testConnection(def.test, currentChanges());
			if (check.ok) choicesRefresh += 1;
		} catch (cause) {
			errors = fieldErrors(cause);
			requestError = describe(cause);
		} finally {
			testing = false;
		}
	}

	function discard(): void {
		if (saved) apply(saved);
		check = null;
	}

	function labelOf(name: string): string {
		const field = fields.find((candidate) => candidate.name === name);
		return field?.label ? t(field.label) : name;
	}

	function fieldId(field: FieldDef): string {
		return `${def.section}-${field.name}`;
	}

	/** Address and secret are filled in (saved or typed), so a list from the server can work. */
	function connectionReady(secret: string): boolean {
		return !!form.text.url && hasSecret(secret);
	}

	const libraryReady = $derived(connectionReady('token'));
	const indexerReady = $derived(connectionReady('api_key'));

	/** A newly typed secret, or a stored one that is not marked for removal and still fits. */
	function hasSecret(name: string): boolean {
		if (form.secrets[name]?.trim()) return true;
		return saved?.[`${name}_set`] === true && !form.removed[name] && !typeAgain(name);
	}

	/** The address leads to another server than the one the stored secret is for. */
	function typeAgain(name: string): boolean {
		const field = fields.find((candidate) => candidate.name === name);
		return !!field && !!saved && needsSecretAgain(field, form, saved);
	}

	/** The AI provider can be asked for its models: address or key are there. */
	function modelsReady(provider: string): boolean {
		if (provider === 'ollama') return !!form.text.ollama_url && !typeAgain('ollama_api_key');
		if (provider === 'openai_compatible') {
			return !!form.text.openai_compatible_url && !typeAgain('openai_compatible_api_key');
		}
		return hasSecret(`${provider}_api_key`);
	}

	/** Positions of the slots of a `providers` field. */
	function slotNumbers(field: FieldDef): number[] {
		return (form.lists[field.name] ?? []).map((_slot, index) => index);
	}

	/** The form values with the provider whose models a field lists (also a fallback). */
	function modelRequest(field: FieldDef): () => SectionChanges {
		return () => ({ ...currentChanges(), provider: field.provider ?? form.text.provider });
	}

	const testOffered = $derived(offersTest(def, form));

	const inputClass = 'rounded-md border bg-surface px-3 py-1.5 text-sm';
</script>

{#snippet hint(field: FieldDef)}
	{@const error = errorFor(errors, field.name)}
	{#if error || field.help}
		<div id={`${fieldId(field)}-hint`} class="grid gap-0.5 text-sm">
			{#if error}
				<p class="text-danger">{error}</p>
			{/if}
			{#if field.help}
				<p class="text-fg-muted">{t(field.help)}</p>
			{/if}
		</div>
	{/if}
{/snippet}

{#snippet input(field: FieldDef)}
	{@const id = fieldId(field)}
	{@const error = errorFor(errors, field.name)}
	{@const described = error || field.help ? `${id}-hint` : undefined}
	{#if field.kind === 'secret'}
		<SecretField
			{id}
			label={labelOf(field.name)}
			help={field.help ? t(field.help) : undefined}
			isSet={saved?.[`${field.name}_set`] === true}
			bind:value={form.secrets[field.name]}
			bind:removed={form.removed[field.name]}
			{error}
		/>
	{:else if field.kind === 'paths'}
		<PathMappingsField
			{id}
			label={labelOf(field.name)}
			help={field.help ? t(field.help) : undefined}
			bind:rows={form.paths[field.name]}
			{error}
		/>
	{:else if field.kind === 'library'}
		<LibraryField
			{id}
			label={labelOf(field.name)}
			help={field.help ? t(field.help) : undefined}
			bind:value={form.text[field.name]}
			request={field.savedConnection ? () => ({}) : currentChanges}
			ready={field.savedConnection || libraryReady}
			refresh={choicesRefresh}
			{error}
		/>
	{:else if field.kind === 'model'}
		<ModelField
			{id}
			label={labelOf(field.name)}
			help={field.help ? t(field.help) : undefined}
			placeholder={field.placeholder}
			bind:value={form.text[field.name]}
			request={modelRequest(field)}
			ready={modelsReady(field.provider ?? form.text.provider)}
			refresh={choicesRefresh}
			{error}
		/>
	{:else if field.kind === 'indexer'}
		<IndexerField
			{id}
			label={labelOf(field.name)}
			help={field.help ? t(field.help) : undefined}
			bind:value={form.text[field.name]}
			request={currentChanges}
			ready={indexerReady}
			refresh={choicesRefresh}
			{error}
		/>
	{:else if field.kind === 'number'}
		<div class="grid content-start gap-1">
			<label for={id} class="text-sm font-medium">{labelOf(field.name)}</label>
			<input
				{id}
				type="number"
				bind:value={form.numbers[field.name]}
				min={field.min}
				max={field.max}
				step={field.step ?? 1}
				placeholder={field.nullable ? t('settings.noLimit') : undefined}
				aria-describedby={described}
				aria-invalid={error ? 'true' : undefined}
				class={[inputClass, 'max-w-48', error ? 'border-danger' : 'border-border']}
			/>
			{@render hint(field)}
		</div>
	{:else if field.kind === 'toggle'}
		<div class="grid gap-1">
			<label class="flex items-center gap-2 text-sm font-medium">
				<input
					{id}
					type="checkbox"
					bind:checked={form.flags[field.name]}
					aria-describedby={described}
					class="size-4 accent-accent"
				/>
				{labelOf(field.name)}
			</label>
			{@render hint(field)}
		</div>
	{:else if field.kind === 'heading'}
		<h3 class="border-t border-border pt-3 text-sm font-semibold">{labelOf(field.name)}</h3>
	{:else if field.kind === 'providers'}
		<fieldset {id} class="grid gap-1" aria-describedby={described}>
			<legend class="text-sm font-medium">{labelOf(field.name)}</legend>
			<div class="grid gap-2 sm:grid-cols-3">
				{#each slotNumbers(field) as index (index)}
					<label class="grid gap-1 text-xs text-fg-muted">
						{t('settings.ai.fallbackSlot', { number: index + 1 })}
						<select
							bind:value={form.lists[field.name][index]}
							class={[inputClass, 'w-full min-w-0', error ? 'border-danger' : 'border-border']}
						>
							<option value="">{t('settings.ai.providerNone')}</option>
							{#each field.options ?? [] as option (option.value)}
								{#if option.value !== form.text.provider}
									<option value={option.value}>{t(option.label)}</option>
								{/if}
							{/each}
						</select>
					</label>
				{/each}
			</div>
			{@render hint(field)}
		</fieldset>
	{:else if field.kind === 'select'}
		<div class="grid gap-1">
			<label for={id} class="text-sm font-medium">{labelOf(field.name)}</label>
			<select
				{id}
				bind:value={form.text[field.name]}
				aria-describedby={described}
				aria-invalid={error ? 'true' : undefined}
				class={[inputClass, error ? 'border-danger' : 'border-border']}
			>
				{#each field.options ?? [] as option (option.value)}
					<option value={option.value}>{t(option.label)}</option>
				{/each}
			</select>
			{@render hint(field)}
		</div>
	{:else if isTextKind(field.kind)}
		<div class="grid gap-1">
			<label for={id} class="text-sm font-medium">{labelOf(field.name)}</label>
			<input
				{id}
				type={field.kind === 'url' ? 'url' : 'text'}
				bind:value={form.text[field.name]}
				placeholder={field.placeholder}
				spellcheck="false"
				autocomplete="off"
				aria-describedby={described}
				aria-invalid={error ? 'true' : undefined}
				class={[
					inputClass,
					field.kind === 'template' && 'font-mono',
					error ? 'border-danger' : 'border-border'
				]}
			/>
			{@render hint(field)}
		</div>
	{/if}
{/snippet}

<section
	class="rounded-lg border border-border bg-surface-raised"
	aria-labelledby={`${def.section}-title`}
>
	<header class="border-b border-border px-4 py-3">
		<h2 id={`${def.section}-title`} class="font-semibold">{t(def.title)}</h2>
		{#if def.description}
			<p class="mt-0.5 text-sm text-fg-muted">{t(def.description)}</p>
		{/if}
	</header>

	{#if loadError}
		<div class="grid justify-items-start gap-3 px-4 py-6" role="alert">
			<p class="text-danger">
				{loadError.status === null
					? t('error.network')
					: t('error.http', { status: loadError.status })}
			</p>
			<button
				type="button"
				onclick={load}
				class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg"
			>
				{t('common.retry')}
			</button>
		</div>
	{:else if !saved}
		<p class="px-4 py-6 text-fg-muted">{t('common.loading')}</p>
	{:else}
		<form novalidate onsubmit={save} class="grid grid-cols-1 gap-4 px-4 py-4">
			{#each def.fields as field (field.name)}
				{#if isVisible(field, form)}
					{@render input(field)}
				{/if}
			{/each}

			{#if extras.length > 0}
				<div class="grid gap-4 border-t border-border pt-4">
					<p class="text-sm text-fg-muted">{t('settings.more')}</p>
					{#each extras as field (field.name)}
						{@render input(field)}
					{/each}
				</div>
			{/if}

			{#if check}
				<TestResult {check} {labelOf} />
			{/if}

			<div class="flex flex-wrap items-center gap-2 border-t border-border pt-4">
				<button
					type="submit"
					disabled={!dirty || saving}
					class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-fg disabled:opacity-50"
				>
					{saving ? t('settings.saving') : t('settings.save')}
				</button>
				{#if testOffered}
					<button
						type="button"
						onclick={runTest}
						disabled={testing}
						title={t('settings.test.hint')}
						class="rounded-md border border-border px-3 py-1.5 text-sm font-medium hover:bg-surface-sunken disabled:opacity-50"
					>
						{testing ? t('settings.testing') : t('settings.test')}
					</button>
				{/if}
				{#if dirty}
					<button
						type="button"
						onclick={discard}
						class="rounded-md px-3 py-1.5 text-sm text-fg-muted hover:bg-surface-sunken hover:text-fg"
					>
						{t('settings.discard')}
					</button>
				{/if}
				<p class="text-sm" aria-live="polite">
					{#if requestError}
						<span class="text-danger">{requestError}</span>
					{:else if dirty}
						<span class="text-warn">{t('settings.unsaved')}</span>
					{:else if justSaved}
						<span class="text-ok">{t('settings.saved')}</span>
					{/if}
				</p>
			</div>
		</form>
	{/if}
	{#if children && saved}
		<div class="border-t border-border px-4 py-4">{@render children()}</div>
	{/if}
</section>
