<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- The installed version and the pause: AIO's own switch for automatic updates. -->
<template>
	<NcSettingsSection name="Actualizaciones" :description="`Versión instalada: ${version}`">
		<NcNoteCard v-if="error" type="error" :text="error" />
		<template v-if="settings">
			<NcCheckboxRadioSwitch
				type="switch"
				:modelValue="!settings.automatic_updates"
				:disabled="saving || !settings.daily_backup"
				@update:modelValue="pause">
				Pausar las actualizaciones automáticas
			</NcCheckboxRadioSwitch>
			<NcNoteCard
				v-if="!settings.daily_backup"
				type="warning"
				text="La copia de seguridad diaria está apagada. La suite se actualiza después de esa copia, así que tampoco se está actualizando." />
			<NcNoteCard
				v-else-if="!settings.automatic_updates"
				type="warning"
				text="Las actualizaciones están pausadas hasta que quites la pausa. Las copias de seguridad siguen cada día." />
			<p v-else>
				La suite y las aplicaciones de la tienda se actualizan en la ventana nocturna, después de la copia de
				seguridad. Si pausas las actualizaciones, se quedan en la versión que tienen y las copias siguen cada día.
			</p>
		</template>
	</NcSettingsSection>
</template>

<script>
import { loadState } from '@nextcloud/initial-state'
import NcCheckboxRadioSwitch from '@nextcloud/vue/components/NcCheckboxRadioSwitch'
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import { ask } from './api.js'

export default {
	name: 'UpdatesSection',
	components: { NcCheckboxRadioSwitch, NcNoteCard, NcSettingsSection },
	emits: ['changed'],
	data() {
		return { version: loadState('aps_suite', 'version'), settings: null, saving: false, error: '' }
	},

	async mounted() {
		try {
			this.settings = await ask('GET', 'aio-settings')
		} catch {
			this.error = 'No se pudo leer si las actualizaciones están pausadas. Recarga la página en unos minutos.'
		}
	},

	methods: {
		async pause(paused) {
			this.saving = true
			this.error = ''
			try {
				this.settings = await ask('PUT', 'automatic-updates', { enabled: !paused })
				this.$emit('changed')
			} catch {
				this.error = 'No se pudo guardar el cambio. Inténtalo de nuevo en unos minutos.'
			}
			this.saving = false
		},
	},
}
</script>
