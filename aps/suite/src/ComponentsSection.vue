<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- The Components: a switch each, which says what will run after the next ventana nocturna. -->
<template>
	<NcSettingsSection
		name="Componentes"
		description="Partes de la suite que puedes apagar si tu centro no las usa. El cambio se guarda de inmediato y se aplica en la próxima ventana nocturna, también con las actualizaciones pausadas. Apagar un componente no borra nada.">
		<NcNoteCard v-if="error" type="error" :text="error" />
		<p v-if="components.length && start === null">
			Sin la copia de seguridad diaria no hay ventana nocturna en que aplicar un cambio.
		</p>
		<ul>
			<li v-for="component in components" :key="component.id" class="component">
				<NcCheckboxRadioSwitch
					type="switch"
					:modelValue="component.chosen"
					:disabled="saving || start === null || (!component.chosen && !component.on && component.refused !== null)"
					@update:modelValue="choose(component, $event)">
					{{ component.name }}
				</NcCheckboxRadioSwitch>
				<p>{{ component.lost }}</p>
				<NcNoteCard v-if="component.chosen !== component.on" type="info" :text="pending(component)" />
				<NcNoteCard v-else-if="!component.on && component.refused" type="warning" :text="component.refused" />
			</li>
		</ul>
	</NcSettingsSection>
</template>

<script>
import NcCheckboxRadioSwitch from '@nextcloud/vue/components/NcCheckboxRadioSwitch'
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import { ask } from './api.js'

const NOT_READ = 'No se pudieron leer los componentes. Recarga la página en unos minutos.'

export default {
	name: 'ComponentsSection',
	components: { NcCheckboxRadioSwitch, NcNoteCard, NcSettingsSection },
	emits: ['changed'],
	data() {
		return { components: [], start: null, asked: 0, saving: false, error: '' }
	},

	mounted() {
		this.load()
	},

	methods: {
		async load() {
			this.error = ''
			try {
				[this.components] = await Promise.all([ask('GET', 'components'), this.readStart()])
			} catch {
				this.error = NOT_READ
			}
		},

		async readStart() {
			const asked = ++this.asked
			const { start } = await ask('GET', 'night-window')
			// The window moved meanwhile and the hour was asked again: only the last answer counts.
			if (asked === this.asked) {
				this.start = start
			}
		},

		/** Reads the hour alone: a choice made meanwhile is newer than the components a reading would bring. */
		async windowMoved() {
			try {
				await this.readStart()
			} catch {
				this.error = NOT_READ
			}
		},

		pending(component) {
			const window = `en la próxima ventana nocturna, que empieza a las ${this.start}.`
			return component.chosen ? `Se enciende ${window}` : `Se apaga ${window} Hasta entonces sigue funcionando.`
		},

		async choose(component, enabled) {
			this.saving = true
			this.error = ''
			try {
				this.components = await ask('PUT', 'components', { component: component.id, enabled })
				this.$emit('changed')
			} catch {
				this.error = 'No se pudo guardar el cambio. Inténtalo de nuevo en unos minutos.'
			}
			this.saving = false
		},
	},
}
</script>

<style scoped>
.component {
	margin-block-end: calc(4 * var(--default-grid-baseline));
	max-width: 900px;
}
</style>
