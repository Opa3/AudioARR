<script lang="ts">
	import { resolve } from '$app/paths';
	import { t } from '#lib/i18n/index.svelte.ts';
	import DeliveryList from '#lib/notifications/DeliveryList.svelte';
	import SummaryNow from '#lib/notifications/SummaryNow.svelte';
	import SectionForm from '#lib/settings/SectionForm.svelte';
	import { email, matrix, notifications, ntfy, webhook } from '#lib/settings/sections.ts';

	/** Counts summaries sent by hand, so the list below shows them right away. */
	let sent = $state(0);
</script>

<p class="mb-4 text-sm">
	<a href={resolve('/app/profile/notifications')} class="link">
		{t('personal.ownLink')}
	</a>
</p>
<SectionForm def={notifications} />
<SectionForm def={email} />
<SectionForm def={matrix} />
<SectionForm def={ntfy} />
<SectionForm def={webhook} />
<SummaryNow onsent={() => (sent += 1)} />
{#key sent}
	<DeliveryList />
{/key}
