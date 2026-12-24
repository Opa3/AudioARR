<script lang="ts">
	import type { HermesTool } from '#lib/api/hermes.ts';
	import Card from '#lib/components/Card.svelte';
	import { hasMessage, t } from '#lib/i18n/index.svelte.ts';
	import StatusBadge from '#lib/wishes/StatusBadge.svelte';
	import { toolName } from './snippets';

	/**
	 * The tools Hermes gets, by the names Hermes gives them. A tool behind a switch says which
	 * one; one that removes something says so too.
	 */
	let { tools }: { tools: readonly HermesTool[] } = $props();

	/** In the language of the page; a tool without a text of its own shows its title. */
	function about(tool: HermesTool): string {
		const key = `hermes.tool.${tool.name}`;
		return hasMessage(key) ? t(key) : tool.title;
	}
</script>

<Card id="hermes-tools" title={t('hermes.tools.title')} text={t('hermes.tools.text')} flush>
	<ul class="divide-y divide-border">
		{#each tools as tool (tool.name)}
			<li class="grid gap-1 px-4 py-3">
				<div class="flex flex-wrap items-center gap-2">
					<code class="font-mono text-sm [overflow-wrap:anywhere]">{toolName(tool.name)}</code>
					<StatusBadge
						label={tool.read_only ? t('hermes.tools.readOnly') : t('hermes.tools.changes')}
						tone={tool.read_only ? 'muted' : 'warn'}
					/>
					{#if tool.destructive}
						<StatusBadge label={t('hermes.tools.destructive')} tone="danger" />
					{/if}
					{#if tool.switch}
						<StatusBadge label={t(`hermes.tools.switch.${tool.switch}`)} tone="muted" />
					{/if}
				</div>
				<p class="text-sm text-fg-muted">{about(tool)}</p>
			</li>
		{/each}
	</ul>
</Card>
