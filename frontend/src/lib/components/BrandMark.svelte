<script lang="ts">
	/**
	 * The mark of AudioARR: four bars of a level meter, with the name next to it. Takes the colour
	 * of the text around it. The name is set in the text face (Hanken Grotesk, bold, as the
	 * prototype), in both areas.
	 */
	let { large = false }: { large?: boolean } = $props();
</script>

<span
	class={[
		'inline-flex items-center leading-none font-bold tracking-tight text-fg',
		large ? 'gap-3 text-[1.75rem]' : 'gap-2.5 text-[1.1875rem]'
	]}
>
	<svg
		aria-hidden="true"
		viewBox="0 0 24 24"
		fill="currentColor"
		class={['shrink-0', large ? 'size-8' : 'size-[1.375rem]']}
	>
		<rect x="1" y="9" width="4" height="13" rx="1.1" />
		<rect x="7.3" y="2" width="4" height="20" rx="1.1" />
		<rect x="13.6" y="6" width="4" height="16" rx="1.1" />
		<rect x="19.9" y="13" width="3.1" height="9" rx="1.1" />
	</svg>
	<span>Audio<span class="text-fg-faint">ARR</span></span>
</span>
