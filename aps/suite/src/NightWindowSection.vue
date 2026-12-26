<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- The ventana nocturna, in the centre's time: the hour of AIO's daily backup. -->
<template>
	<NcSettingsSection
		name="Ventana nocturna"
		description="Una vez al día la suite hace la copia de seguridad, se actualiza y se reinicia. Durante esa hora la suite se cierra y nadie puede usarla: elige una en que nadie trabaje.">
		<NcNoteCard v-if="error" type="error" :text="error" />
		<div v-if="start" class="night-window">
			<NcSelect
				:modelValue="hour(start)"
				:options="hours"
				:clearable="false"
				:filterBy="startsWith"
				:disabled="saving"
				inputLabel="Hora de tu centro"
				@update:modelValue="move" />
			<p v-if="clockChange">
				Cuando cambie la hora, el {{ clockChange.date }}, la ventana pasará a empezar a las {{ clockChange.start }}.
				Si prefieres otra hora, muévela a partir del día siguiente.
			</p>
		</div>
		<p v-else-if="start === null">
			Sin la copia de seguridad diaria no hay ventana nocturna.
		</p>
	</NcSettingsSection>
</template>

<script>
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSelect from '@nextcloud/vue/components/NcSelect'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import { ask } from './api.js'

/**
 * The window that starts at an hour, as its choice.
 *
 * @param {string} start HH:MM
 */
function hour(start) {
	const [hours, minutes] = start.split(':')
	return { start, label: `${start}–${String((Number(hours) + 1) % 24).padStart(2, '0')}:${minutes}` }
}

export default {
	name: 'NightWindowSection',
	components: { NcNoteCard, NcSelect, NcSettingsSection },
	emits: ['changed'],
	data() {
		return {
			start: undefined,
			clockChange: null,
			hours: Array.from({ length: 24 }, (_, i) => hour(`${String(i).padStart(2, '0')}:00`)),
			saving: false,
			error: '',
		}
	},

	async mounted() {
		try {
			this.show(await ask('GET', 'night-window'))
		} catch {
			this.error = 'No se pudo leer la ventana nocturna. Recarga la página en unos minutos.'
		}
	},

	methods: {
		hour,
		// «13» finds 13:00–14:00 alone, not the window that ends then.
		startsWith: (option, label, search) => label.startsWith(search),
		show(nightWindow) {
			this.start = nightWindow.start
			this.clockChange = nightWindow.clock_change
		},

		async move({ start }) {
			this.saving = true
			this.error = ''
			try {
				this.show(await ask('PUT', 'night-window', { start }))
				this.$emit('changed')
			} catch {
				this.error = 'No se pudo mover la ventana nocturna. Inténtalo de nuevo en unos minutos.'
			}
			this.saving = false
		},
	},
}
</script>
