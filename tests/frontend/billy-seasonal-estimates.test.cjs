const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { test } = require('node:test')
const { JSDOM } = require('jsdom')

const frontend = path.join(__dirname, '../../custom_components/bill_tracker/frontend')
const read = name => fs.readFileSync(path.join(frontend, name), 'utf8')
const withoutImports = name => read(name)
  .replace(/^import '[^']+'\n/gm, '')
  .replace(/^import\s*\{[\s\S]*?\}\s*from\s*'[^']+'\s*/gm, '')

function fixture(t, profile, language = 'it') {
  const dom = new JSDOM('<!doctype html>', { runScripts: 'outside-only', url: 'https://ha.example/billy' })
  t.after(() => dom.window.close())
  dom.window.console.info = () => {}
  dom.window.eval([
    read('billy-extra-i18n.js').replace(/^export /gm, ''),
    read('bill-tracker-i18n.js').replace(/^export /gm, ''),
    read('billy-cashflow.js').replace(/^export /gm, ''),
    withoutImports('billy-panel.js'), withoutImports('billy-widgets.js'), withoutImports('bill-tracker-card-impl.js'),
  ].join('\n'))
  const category = { id: 'power', name: 'Elettricità', enabled: true, interval_months: 1, color: '#03a9f4',
    placeholder: { enabled: false, day: 1, amount_mode: 'last', fixed_amount: 0, start_month: '', due_day: null },
    ...(profile ? { estimate_profile: profile } : {}) }
  const data = { categories: [category], active_categories: [category], expenses: [], payers: [], default_split: [], current_month_unpaid_bills: [] }
  const calls = []
  const hass = { language, locale: { language }, config: { currency: 'EUR' }, callWS: async request => { calls.push(request); return request.type === 'bill_tracker/list' ? data : {} } }
  const panel = dom.window.document.createElement('billy-settings')
  panel._data = data
  panel._hass = hass
  panel._render()
  return { panel, calls }
}

test('seasonal settings load the saved profile and post all fields', async t => {
  const monthly = Array(12).fill(null)
  monthly[3] = 300
  const f = fixture(t, { seasonal_history: true, monthly, adjust_percent: 14.29, adjust_from: '2027-01' })
  f.panel._openCategory('power')
  const form = f.panel.shadowRoot.querySelector('#category-form')
  assert.ok(form.querySelector('[data-seasonal]'))
  assert.equal(form.elements.seasonal_history.checked, true)
  assert.equal(form.elements.seasonal_month_3.value, '300')
  assert.equal(form.elements.seasonal_month_0.value, '')
  assert.equal(form.elements.seasonal_adjust_percent.value, '14.29')
  assert.equal(form.elements.seasonal_adjust_from.value, '2027-01')
  assert.match(form.textContent, /Stagionalità delle stime/)
  form.elements.seasonal_month_10.value = '260.5'
  await f.panel._saveCategory({ preventDefault() {}, currentTarget: form }, 'power')
  const posted = f.calls.find(row => row.type === 'bill_tracker/category/update').estimate_profile
  const expected = Array(12).fill(null)
  expected[3] = 300
  expected[10] = 260.5
  assert.deepEqual(JSON.parse(JSON.stringify(posted)), { seasonal_history: true, monthly: expected, adjust_percent: 14.29, adjust_from: '2027-01' })
})

test('a type without profile posts an empty profile', async t => {
  const f = fixture(t, null, 'en')
  f.panel._openCategory('power')
  const form = f.panel.shadowRoot.querySelector('#category-form')
  assert.equal(form.elements.seasonal_history.checked, false)
  assert.match(form.textContent, /Seasonal estimates/)
  await f.panel._saveCategory({ preventDefault() {}, currentTarget: form }, 'power')
  const posted = f.calls.find(row => row.type === 'bill_tracker/category/update').estimate_profile
  assert.deepEqual(JSON.parse(JSON.stringify(posted)), { seasonal_history: false, monthly: Array(12).fill(null), adjust_percent: 0, adjust_from: '' })
})
