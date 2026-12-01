# Dynamic Reporting Dashboard

Configurable analytics dashboards for any Odoo model.

## Setup
1. Install the module. If `memo.model` / `account.move` exist, the **Request Applications** and **Accounting** dashboards are created automatically.
   Installed the request module later? Use *Reporting Dashboard › Configuration › Load Preset Dashboards*.
2. *Configuration › Dashboards*: pick the model, then map the fields
   - **Field Mapping**: date, status, type (e.g. `memo_type_key`), department, employee, branch
   - **Amounts**: a field on the record, or *Sum of lines* (`product_ids` → `sub_total_amount`, `used_amount`, `quantity_available`, item)
   - **Workflow**: technical status values for pending / approved / done / refused, plus *Measure Approval Speed*
   - **Sub Reports**: one menu entry per domain, with a report kind (cash advance, retirement, procurement, store, leave, accounting, generic)
   - **Display**: columns of the recent-records table, extra breakdown fields, forecast window
3. Give users the *Reporting Dashboard / User* group (Administrator can configure). Restrict a dashboard to groups with *Visible to Groups*.

## Notes
- Approval speed reads the chatter tracking of the status field, so the field must be tracked (`tracking=True`).
- Leave days: set the *Leave Days Field* on the Leave sub report so that days are counted (otherwise requests are counted).
- Forecasts use a least-squares trend over the last N months (Display tab).
- Every card, table row and most chart segments open the matching records.
