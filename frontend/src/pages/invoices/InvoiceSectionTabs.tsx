import { NavLink } from 'react-router-dom'

/** "All invoices | Recurring" strip at the top of the invoices area. */
export function InvoiceSectionTabs() {
  return (
    <nav className="flat-tabs invoice-section-tabs" aria-label="Invoices">
      <NavLink to="/invoices" end>
        All invoices
      </NavLink>
      <NavLink to="/invoices/recurring">Recurring</NavLink>
    </nav>
  )
}
