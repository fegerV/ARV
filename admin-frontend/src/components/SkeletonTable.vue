<script setup lang="ts">
withDefaults(defineProps<{ rows?: number; columns?: number }>(), { rows: 6, columns: 5 })
</script>

<template>
  <div class="table-wrap" aria-busy="true" aria-label="Загрузка данных">
    <table class="data-table">
      <tbody>
        <tr v-for="row in rows" :key="row">
          <td v-for="column in columns" :key="column">
            <div class="skeleton skeleton-row" :class="{ short: column === columns, tiny: column === columns - 1 }" />
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
