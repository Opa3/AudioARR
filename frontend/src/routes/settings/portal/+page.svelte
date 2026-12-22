<script lang="ts">
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { portal } from '#lib/settings/sections.ts';
	import { t } from '#lib/i18n/index.svelte.ts';
	import { resolve } from '$app/paths';
</script>

<SectionForm def={portal} />
<p class="text-sm text-fg-muted">
	<a href={resolve('/users')} class="link">
		{t('settings.portal.usersLink')}
	</a>
</p>
