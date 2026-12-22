<script lang="ts">
	import { toneDot, type Tone } from './labels';

	let { label, tone }: { label: string; tone: Tone } = $props();
</script>

<!-- A quiet tag: the dot carries the state, the label stays in the text colour. -->
<span
	class="inline-flex items-center gap-1.5 rounded-[5px] border border-border bg-surface-raised px-2 py-0.5 text-xs font-semibold whitespace-nowrap text-fg"
>
	<span class={['size-1.5 shrink-0 rounded-full', toneDot[tone]]} aria-hidden="true"></span>
	{label}
</span>
