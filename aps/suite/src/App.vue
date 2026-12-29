<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- «Administración de la suite»: one component per section, in order. A section that changes something emits
  «changed» once the change is recorded, and the history shows it. -->
<template>
	<EntranceNotices />
	<AccountsSection v-if="review" @changed="$refs.history.load()" />
	<UpdatesSection @changed="$refs.history.load()" />
	<NightWindowSection @changed="$refs.history.load(), $refs.components.windowMoved()" />
	<BackupSection @changed="$refs.history.load()" />
	<ComponentsSection ref="components" @changed="$refs.history.load()" />
	<AppsSection />
	<HistorySection ref="history" />
	<UninstallSection />
</template>

<script>
import { loadState } from '@nextcloud/initial-state'
import AccountsSection from './AccountsSection.vue'
import AppsSection from './AppsSection.vue'
import BackupSection from './BackupSection.vue'
import ComponentsSection from './ComponentsSection.vue'
import EntranceNotices from './EntranceNotices.vue'
import HistorySection from './HistorySection.vue'
import NightWindowSection from './NightWindowSection.vue'
import UninstallSection from './UninstallSection.vue'
import UpdatesSection from './UpdatesSection.vue'

export default {
	name: 'App',
	components: { AccountsSection, AppsSection, BackupSection, ComponentsSection, EntranceNotices, HistorySection, NightWindowSection, UninstallSection, UpdatesSection },
	data() {
		return { review: loadState('aps_suite', 'review') }
	},
}
</script>
