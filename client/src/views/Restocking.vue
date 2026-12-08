<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <!-- Budget slider -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.budget') }}</h3>
          <div class="budget-value">{{ formatMoney(budget) }}</div>
        </div>
        <input
          v-model.number="budget"
          type="range"
          class="budget-slider"
          min="0"
          :max="maxBudget"
          :step="BUDGET_STEP"
          :disabled="maxBudget === 0"
          :aria-label="t('restocking.budget')"
        />
        <div class="slider-scale">
          <span>{{ formatMoney(0) }}</span>
          <span class="slider-hint">{{ t('restocking.budgetHint') }}</span>
          <span>{{ formatMoney(maxBudget) }}</span>
        </div>
      </div>

      <!-- Summary -->
      <div class="stats-grid">
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.selectedItems') }}</div>
          <div class="stat-value">{{ selectedRows.length }}</div>
        </div>
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.orderTotal') }}</div>
          <div class="stat-value">{{ formatMoney(orderTotal) }}</div>
        </div>
        <div class="stat-card success">
          <div class="stat-label">{{ t('restocking.remainingBudget') }}</div>
          <div class="stat-value">{{ formatMoney(remainingBudget) }}</div>
        </div>
        <div class="stat-card">
          <div class="stat-label">{{ t('restocking.orderLeadTime') }}</div>
          <div class="stat-value">{{ orderLeadTime > 0 ? t('restocking.days', { count: orderLeadTime }) : '-' }}</div>
        </div>
      </div>

      <!-- Recommendation table -->
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">{{ t('restocking.recommendedItems') }} ({{ rows.length }})</h3>
          <button
            type="button"
            class="place-order-btn"
            :disabled="selectedRows.length === 0 || submitting"
            @click="placeOrder"
          >
            {{ submitting ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="submitError" class="error" role="alert">{{ submitError }}</div>
        <div v-if="successOrder" class="success-banner" role="status">
          {{ t('restocking.success', { orderNumber: successOrder.order_number, days: successOrder.lead_time_days }) }}
          <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
        </div>

        <div v-if="rows.length === 0" class="empty-state">
          {{ hasAnyGap ? t('restocking.emptyState') : t('restocking.noGaps') }}
        </div>
        <div v-else class="table-container">
          <table class="restocking-table">
            <thead>
              <tr>
                <th class="col-check"></th>
                <th>{{ t('restocking.table.item') }}</th>
                <th>{{ t('restocking.table.trend') }}</th>
                <th class="num">{{ t('restocking.table.currentDemand') }}</th>
                <th class="num">{{ t('restocking.table.forecastedDemand') }}</th>
                <th class="num">{{ t('restocking.table.gap') }}</th>
                <th class="num">{{ t('restocking.table.unitCost') }}</th>
                <th class="num">{{ t('restocking.table.leadTime') }}</th>
                <th class="num">{{ t('restocking.table.quantity') }}</th>
                <th class="num">{{ t('restocking.table.lineTotal') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="row in rows" :key="row.item_sku" :class="{ unchecked: !row.checked }">
                <td class="col-check">
                  <input
                    type="checkbox"
                    :checked="row.checked"
                    :aria-label="t('restocking.table.select', { name: translateProductName(row.item_name) })"
                    @change="toggleRow(row, $event)"
                  />
                </td>
                <td>
                  <strong>{{ translateProductName(row.item_name) }}</strong>
                  <div class="sku">{{ row.item_sku }}</div>
                </td>
                <td>
                  <span :class="['badge', row.trend]">{{ t(`trends.${row.trend}`) }}</span>
                </td>
                <td class="num">{{ row.current_demand.toLocaleString() }}</td>
                <td class="num">{{ row.forecasted_demand.toLocaleString() }}</td>
                <td class="num">{{ row.gap.toLocaleString() }}</td>
                <td class="num">{{ formatMoney(row.unit_cost, 2) }}</td>
                <td class="num">{{ row.lead_time_days }}</td>
                <td class="num">
                  <input
                    type="number"
                    class="qty-input"
                    min="1"
                    step="1"
                    :value="row.quantity"
                    :disabled="!row.checked"
                    :aria-label="t('restocking.table.quantity')"
                    @change="setQuantity(row, $event)"
                  />
                </td>
                <td class="num"><strong>{{ row.checked ? formatMoney(row.lineTotal, 2) : '-' }}</strong></td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

// Slider granularity in USD (the backend's base currency).
const BUDGET_STEP = 500

export default {
  name: 'Restocking',
  setup() {
    const { t, currentCurrency, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const demand = ref([])
    const budget = ref(0) // always USD; only converted for display
    // Per-SKU user edits: { [sku]: { checked, quantity } }
    const selection = ref({})
    const submitting = ref(false)
    const submitError = ref(null)
    const successOrder = ref(null)

    // Display-only formatting; the helper converts USD to JPY when the locale is Japanese.
    const formatMoney = (amountUsd, decimals = 0) =>
      formatCurrencyWithDecimals(amountUsd, currentCurrency.value, decimals)

    // Items with a positive demand gap, decorated with the gap. Items whose demand is
    // decreasing are excluded even if the gap is positive: we should not stock up on
    // something the forecast says is fading.
    const candidates = computed(() => {
      return demand.value
        .map(item => ({ ...item, gap: item.forecasted_demand - item.current_demand }))
        .filter(item => item.gap > 0 && item.trend !== 'decreasing')
    })

    const hasAnyGap = computed(() => candidates.value.length > 0)

    // Cost of covering every candidate's full gap; defines the slider range.
    const maxBudget = computed(() => {
      const total = candidates.value.reduce((sum, i) => sum + i.gap * i.unit_cost, 0)
      return Math.ceil(total / BUDGET_STEP) * BUDGET_STEP
    })

    // Recommendation: greedy fill by largest gap first (ties broken by SKU so the order
    // is deterministic). For each item we take min(gap, floor(remaining / unit_cost)).
    // - If the full gap fits we take all of it.
    // - If it does not, we take the partial quantity that still fits (only if >= 1 unit).
    // - Either way we then keep going, so cheaper later items can use leftover budget.
    // Integer unit counts and a shrinking `remaining` guarantee total <= budget.
    const recommendation = computed(() => {
      const sorted = [...candidates.value].sort(
        (a, b) => b.gap - a.gap || a.item_sku.localeCompare(b.item_sku)
      )
      let remaining = budget.value
      const result = []
      for (const item of sorted) {
        const affordable = Math.floor(remaining / item.unit_cost)
        const quantity = Math.min(item.gap, affordable)
        if (quantity >= 1) {
          result.push({ item, quantity })
          remaining -= quantity * item.unit_cost
        }
      }
      return result
    })

    // Reset the user's edits whenever the recommendation changes (slider move or data load).
    const resetSelection = () => {
      const next = {}
      for (const { item, quantity } of recommendation.value) {
        next[item.item_sku] = { checked: true, quantity }
      }
      selection.value = next
    }
    watch(recommendation, resetSelection)

    // Table rows: recommended items merged with the user's edits.
    const rows = computed(() => {
      return recommendation.value.map(({ item }) => {
        const sel = selection.value[item.item_sku] || { checked: false, quantity: 1 }
        return {
          ...item,
          checked: sel.checked,
          quantity: sel.quantity,
          lineTotal: sel.quantity * item.unit_cost
        }
      })
    })

    const selectedRows = computed(() => rows.value.filter(r => r.checked))
    const orderTotal = computed(() => selectedRows.value.reduce((sum, r) => sum + r.lineTotal, 0))
    const remainingBudget = computed(() => budget.value - orderTotal.value)
    const orderLeadTime = computed(() =>
      selectedRows.value.reduce((max, r) => Math.max(max, r.lead_time_days), 0)
    )

    // Largest quantity this row can take without pushing the order over budget,
    // given every other checked row. Small epsilon avoids float error (e.g. 15.75 * n).
    const maxQuantityFor = (row) => {
      const others = orderTotal.value - (row.checked ? row.lineTotal : 0)
      return Math.floor((budget.value - others) / row.unit_cost + 1e-9)
    }

    const toggleRow = (row, event) => {
      const checked = event.target.checked
      const entry = selection.value[row.item_sku]
      if (!checked) {
        entry.checked = false
        return
      }
      // Re-checking may no longer fit if other rows grew; shrink it, or refuse if even 1 unit does not fit.
      const max = Math.floor((budget.value - orderTotal.value) / row.unit_cost + 1e-9)
      if (max < 1) {
        event.target.checked = false
        return
      }
      entry.quantity = Math.min(entry.quantity, max)
      entry.checked = true
    }

    const setQuantity = (row, event) => {
      let value = Math.floor(Number(event.target.value))
      if (!Number.isFinite(value) || value < 1) value = 1
      // Clamp so the order total can never exceed the budget.
      value = Math.min(value, Math.max(1, maxQuantityFor(row)))
      selection.value[row.item_sku].quantity = value
      // The ref may already hold this value, so force the DOM input to show the clamped number.
      event.target.value = value
    }

    const placeOrder = async () => {
      if (selectedRows.value.length === 0 || submitting.value) return
      submitting.value = true
      submitError.value = null
      successOrder.value = null
      try {
        // The server recomputes prices, so only SKU + quantity and the USD budget are sent.
        successOrder.value = await api.createRestockingOrder({
          items: selectedRows.value.map(r => ({ sku: r.item_sku, quantity: r.quantity })),
          budget: budget.value
        })
        resetSelection()
      } catch (err) {
        submitError.value = err.response?.data?.detail || err.message
      } finally {
        submitting.value = false
      }
    }

    const loadData = async () => {
      try {
        loading.value = true
        error.value = null
        demand.value = await api.getDemandForecasts()
        // Default to roughly half of the maximum, snapped to the slider step.
        budget.value = Math.round(maxBudget.value / 2 / BUDGET_STEP) * BUDGET_STEP
        resetSelection()
      } catch (err) {
        error.value = 'Failed to load demand data: ' + err.message
      } finally {
        loading.value = false
      }
    }

    onMounted(loadData)

    return {
      t,
      BUDGET_STEP,
      loading,
      error,
      budget,
      maxBudget,
      rows,
      hasAnyGap,
      selectedRows,
      orderTotal,
      remainingBudget,
      orderLeadTime,
      submitting,
      submitError,
      successOrder,
      formatMoney,
      translateProductName,
      toggleRow,
      setQuantity,
      placeOrder
    }
  }
}
</script>

<style scoped>
/* Four summary cards fit on one row; the global 280px minimum would wrap the fourth. */
.stats-grid {
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
}

.budget-value {
  font-size: 1.5rem;
  font-weight: 700;
  color: var(--text);
  letter-spacing: -0.025em;
}

.budget-slider {
  width: 100%;
  accent-color: #2563eb;
  cursor: pointer;
}

.budget-slider:disabled {
  cursor: not-allowed;
}

.slider-scale {
  display: flex;
  justify-content: space-between;
  gap: 1rem;
  margin-top: 0.5rem;
  font-size: 0.813rem;
  color: var(--text-muted);
}

.slider-hint {
  text-align: center;
}

.place-order-btn {
  padding: 0.625rem 1.25rem;
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 6px;
  font-weight: 600;
  font-size: 0.875rem;
  cursor: pointer;
  transition: background-color 0.2s ease;
}

.place-order-btn:hover:not(:disabled) {
  background: #1d4ed8;
}

.place-order-btn:disabled {
  background: var(--border-strong);
  cursor: not-allowed;
}

.success-banner {
  background: var(--success-soft);
  border: 1px solid var(--success-border);
  color: var(--success-fg);
  padding: 1rem;
  border-radius: 8px;
  margin: 0 0 1rem;
  font-size: 0.938rem;
}

.success-banner a {
  margin-left: 0.75rem;
  color: var(--accent-text);
  font-weight: 600;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: var(--text-muted);
  font-size: 0.938rem;
}

.restocking-table th.num,
.restocking-table td.num {
  text-align: right;
  white-space: nowrap;
}

.col-check {
  width: 40px;
}

.restocking-table tr.unchecked td {
  color: var(--text-subtle);
}

.sku {
  font-size: 0.75rem;
  color: var(--text-muted);
}

.qty-input {
  width: 80px;
  padding: 0.375rem 0.5rem;
  border: 1px solid var(--border);
  border-radius: 6px;
  text-align: right;
  font-size: 0.875rem;
  color: var(--text);
}

.qty-input:disabled {
  background: var(--surface-alt);
  color: var(--text-subtle);
}

@media (max-width: 768px) {
  .slider-hint {
    display: none;
  }
}
</style>
