<script lang="ts">
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { general, library, m4b } from '#lib/settings/sections.ts';
</script>

<SectionForm def={library} />
<SectionForm def={m4b} />
<SectionForm def={general} />
