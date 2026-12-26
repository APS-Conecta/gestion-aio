<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- «Administración de la suite»: one component per section, in order. A section that changes something emits
  «changed» once the change is recorded, and the history shows it. -->
<template>
	<UpdatesSection @changed="$refs.history.load()" />
	<AppsSection />
	<HistorySection ref="history" />
</template>

<script>
import AppsSection from './AppsSection.vue'
import HistorySection from './HistorySection.vue'
import UpdatesSection from './UpdatesSection.vue'

export default {
	name: 'App',
	components: { AppsSection, HistorySection, UpdatesSection },
}
</script>
