<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- A link to the settings of each of our apps that is on (lib/Settings/Admin.php). -->
<template>
	<NcSettingsSection
		v-if="apps.length"
		name="Configuración de las aplicaciones"
		description="Cada aplicación se configura en su propia página.">
		<div class="apps">
			<NcButton v-for="app in apps" :key="app.url" :href="app.url">
				{{ app.name }}
			</NcButton>
		</div>
	</NcSettingsSection>
</template>

<script>
import { loadState } from '@nextcloud/initial-state'
import NcButton from '@nextcloud/vue/components/NcButton'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'

export default {
	name: 'AppsSection',
	components: { NcButton, NcSettingsSection },
	data() {
		return { apps: loadState('aps_suite', 'apps') }
	},
}
</script>

<style scoped>
.apps {
	display: flex;
	flex-wrap: wrap;
	gap: calc(2 * var(--default-grid-baseline));
}
</style>
