const formatter = new Intl.NumberFormat('en-MY', { maximumFractionDigits: 2 })

export function number(value) {
  return formatter.format(Number(value ?? 0))
}

export function money(value) {
  return 'RM ' + number(value)
}

export function factSummary(fact) {
  if (!fact) return 'No confirmed planning fact.'
  switch (fact.kind) {
    case 'breakdown':
      return `${fact.station} · ${number(fact.fraction * 100)}% capacity · Days ${fact.start}–${fact.end}`
    case 'supplier_delay':
      return `${fact.supplier} · Days ${fact.start}–${fact.end} delayed by ${fact.delay} days`
    case 'bom_change':
      return `${fact.product} · ${fact.qty} × ${fact.material} at ${fact.station} from Day ${fact.effective}`
    case 'quality_hold':
      return `${number(fact.qty)} ${fact.material} units held on Day ${fact.start}`
    case 'yield_drop':
      return `${fact.station} · ${number(fact.scrap * 100)}% scrap · Days ${fact.start}–${fact.end}`
    case 'order':
      return `${fact.order} updated in the simulator order book`
    default:
      return 'Review the original message.'
  }
}
