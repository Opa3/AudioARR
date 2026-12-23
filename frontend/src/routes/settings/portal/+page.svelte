<script lang="ts">
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { setEbooksSwitch } from '#lib/ebooks/switch.svelte.ts';
	import { ebooks, portal } from '#lib/settings/sections.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { resolve } from '$app/paths';
</script>

<SectionForm def={portal} />
<SectionForm def={ebooks} onsaved={(saved) => setEbooksSwitch(saved.enabled === true)} />
<p class="text-sm text-fg-muted">
	<a href={resolve('/users')} class="link">
		{t('settings.portal.usersLink')}
	</a>
</p>
