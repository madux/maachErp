/* ============================================================
   CRM PORTAL — MAIN JS
   ============================================================ */

const CRM = (() => {
    const company_currency_symbol = '₦';
    // ── State ──────────────────────────────────────────────────
    let state = {
        userData:    {},
        activeMenu:  'dashboard',
        records:     [],
        salesOrders: [],
        saleOrderId: null,
        saleOrderStatus: null,
        stages:      [],
        currentRecord: null,
        chartInstances: {},
        leadType: null,
    };

    // ── Init ───────────────────────────────────────────────────
    function init() {
        const meta = document.querySelector('meta[name="crm-user-data"]');
        if (meta) {
            try { state.userData = JSON.parse(meta.getAttribute('content')); } catch(e) {}
        }
        state.activeMenu = state.userData.active_menu || 'dashboard';

        // Topbar user
        document.getElementById('user-name').textContent = state.userData.user_name || 'User';
        document.getElementById('user-avatar').textContent =
            (state.userData.user_name || 'U').charAt(0).toUpperCase();

        // Sidebar toggle
        document.getElementById('sidebar-toggle').addEventListener('click', () => {
            document.getElementById('sidebar').classList.toggle('collapsed');
        });

        // Nav links
        document.querySelectorAll('[data-menu]').forEach(el => {
            el.addEventListener('click', e => {
                e.preventDefault();
                switchMenu(el.dataset.menu);
            });
        });

        switchMenu(state.activeMenu);

        // pointers
        const button = document.querySelector('#leadmenu');
        showPointer(
            button,
            'Start here'
        );
    }

    // ── Menu Switching ─────────────────────────────────────────
    function switchMenu(menu) {
        state.activeMenu = menu;
        document.querySelectorAll('[data-menu]').forEach(el =>
            el.classList.toggle('active', el.dataset.menu === menu));

        const titles = {
            dashboard: 'Dashboard', 
            leads: 'Leads',
            opportunities: 'Opportunities', sales: 'Sales', pipeline: 'Pipeline'
        };
        document.getElementById('page-title').textContent = titles[menu] || 'CRM Portal';

        // Hide all views
        ['view-dashboard','view-list','view-pipeline'].forEach(id => {
            document.getElementById(id).style.display = 'none';
        });

        if (menu === 'dashboard') {
            document.getElementById('view-dashboard').style.display = '';
            loadDashboard();
        } else if (menu === 'pipeline') {
            document.getElementById('view-pipeline').style.display = '';
            loadPipeline();
        } else {
            document.getElementById('view-list').style.display = '';
            loadList(menu);
        }
    }

    // ── API Helper ─────────────────────────────────────────────
    async function rpc(url, params = {}) {
        const resp = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ jsonrpc: '2.0', method: 'call', params })
        });
        const data = await resp.json();
        if (data.error) throw new Error(data.error.data?.message || data.error.message);
        return data.result;
    }

    // ── Toast ──────────────────────────────────────────────────
    function toast(msg, type = 'success') {
        const container = document.getElementById('toast');
        const el = document.createElement('div');
        el.className = `toast-msg ${type}`;
        el.textContent = msg;
        container.appendChild(el);
        setTimeout(() => el.remove(), 3500);
    }

    // ── Dashboard ──────────────────────────────────────────────
    async function loadDashboard() {
        try {
            const d = await rpc('/crm-portal/api/dashboard');
            document.getElementById('kpi-leads').textContent = d.leads_count;
            document.getElementById('kpi-opps').textContent  = d.opps_count;
            document.getElementById('kpi-won').textContent   = d.won_count;
            document.getElementById('kpi-lost').textContent  = d.lost_count;
            document.getElementById('kpi-rev').textContent   = formatMoney(d.total_revenue, d.company_currency);

            renderPipelineChart(d.pipeline);
            renderMonthlyChart(d.monthly_won);
        } catch(e) {
            toast('Failed to load dashboard: ' + e.message, 'error');
        }
    }

    function renderPipelineChart(pipeline) {
        const ctx = document.getElementById('chart-pipeline').getContext('2d');
        if (state.chartInstances.pipeline) state.chartInstances.pipeline.destroy();
        state.chartInstances.pipeline = new Chart(ctx, {
            type: 'bar',
            data: {
                labels: pipeline.map(p => p.stage),
                datasets: [{
                    label: 'Opportunities',
                    data: pipeline.map(p => p.count),
                    backgroundColor: '#714B67CC',
                    borderRadius: 6,
                }, {
                    label: 'Expected Revenue',
                    data: pipeline.map(p => p.revenue),
                    backgroundColor: '#00A09D88',
                    borderRadius: 6,
                    yAxisID: 'y2',
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: true,
                scales: {
                    y:  { beginAtZero: true, title: { display: true, text: 'Count' } },
                    y2: { beginAtZero: true, position: 'right', title: { display: true, text: 'Revenue' }, grid: { drawOnChartArea: false } }
                },
                plugins: { legend: { position: 'bottom' } }
            }
        });
    }

    function renderMonthlyChart(monthly) {
        const ctx = document.getElementById('chart-monthly').getContext('2d');
        if (state.chartInstances.monthly) state.chartInstances.monthly.destroy();
        state.chartInstances.monthly = new Chart(ctx, {
            type: 'line',
            data: {
                labels: monthly.map(m => m.month),
                datasets: [{
                    label: 'Won Deals',
                    data: monthly.map(m => m.count),
                    borderColor: '#28a745',
                    backgroundColor: '#28a74522',
                    fill: true, tension: 0.4, pointRadius: 5,
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: true,
                scales: { y: { beginAtZero: true } },
                plugins: { legend: { position: 'bottom' } }
            }
        });
    }

    // ── List View ──────────────────────────────────────────────
    async function loadList(menu) {
        const tbody = document.getElementById('list-tbody');
        tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;padding:40px"><div class="spinner"></div></td></tr>`;

        try {
            let records;
            let isSales = menu === 'sales';

            if (isSales) {
                records = await rpc('/crm-portal/api/sales');
                state.salesOrders = records;
            } else {
                const typeMap = { 
                    leads: 'lead',
                    opportunities: 
                    'opportunity' };
                records = await rpc('/crm-portal/api/records', { record_type: typeMap[menu] || 'all' });
                state.records = records;
                console.log('What is ', typeMap[menu])
                if (typeMap[menu] === 'lead'){
                    const element = document.querySelector('#openCreateFormBtn2')
                    
                    showPointer(
                        element,
                        'Click to create lead'
                    );
                
                }else if (typeMap[menu] === 'opportunity'){
                    const element = document.querySelector('#openCreateFormBtn3')
                    showPointer(
                        element,
                        'Click to create lead'
                    );
                } 
            }

            renderList(records, isSales);
        } catch(e) {
            toast('Failed to load records: ' + e.message, 'error');
            tbody.innerHTML = `<tr><td colspan="8" class="empty-state"><i class="fa fa-exclamation-circle"></i><p>${e.message}</p></td></tr>`;
        }
    }

    

    function renderList(records, isSales) {
        const tbody = document.getElementById('list-tbody');
        const thead = document.getElementById('list-thead');

        if (isSales) {
            thead.innerHTML = `
                <tr>
                    <th>Reference</th><th>Customer</th><th>Date</th>
                    <th>Status</th><th>Invoice</th><th>Total</th><th>Actions</th>
                </tr>`;
        } else {
            thead.innerHTML = `
                <tr>
                    <th>Name</th><th>Type</th><th>Customer</th><th>Stage</th>
                    <th>Probability</th><th>Expected Revenue</th><th>Deadline</th><th>Actions</th>
                </tr>`;
        }

        if (!records.length) {
            tbody.innerHTML = `<tr><td colspan="8"><div class="empty-state"><i class="fa fa-inbox"></i><p>No records found</p></div></td></tr>`;
            return;
        }

        tbody.innerHTML = records.map(r => {
            if (isSales) {
                return `
                <tr data-so-id="${r.id}">
                    <td><strong>${r.name}</strong></td>
                    <td>${r.partner_name}</td>
                    <td>${r.date_order}</td>
                    <td>${soBadge(r.state)}</td>
                    <td><span class="badge badge-draft">${r.invoice_status || '-'}</span></td>
                    <td>${formatMoney(r.amount_total, r.company_currency)}</td>
                    <td>
                        ${r.state === 'draft' ? `<button class="btn btn-success btn-sm confirm-so" data-id="${r.id}"><i class="fa fa-check"></i> Confirm</button>` : ''}
                        ${r.state === 'sale' ? `<button class="btn btn-info btn-sm gen-invoice" data-id="${r.id}"><i class="fa fa-file-text"></i> Invoice</button>` : ''}
                    </td>
                    <td>
                        <button class="btn btn-secondary btn-sm print-so" data-id="${r.id}">
                            <i class="fa fa-print"></i>
                        </button>
                    </td>
                </tr>`;
            } else {
                return `
                <tr data-crmid="${r.id}" class="crm-row">
                    <td><strong>${escHtml(r.name)}</strong></td>
                    <td>${typeBadge(r.type, r.is_won, r.active)}</td>
                    <td>${escHtml(r.partner_name)}</td>
                    <td>${escHtml(r.stage)}</td>
                    <td>${r.probability}%</td>
                    <td>${formatMoney(r.expected_revenue, r.company_currency)}</td>
                    <td>${r.date_deadline || '-'}</td>
                    <td>
                        <button class="btn btn-primary btn-sm open-crm" data-id="${r.id}"><i class="fa fa-eye"></i></button>
                        ${!r.is_won ? `<button class="btn btn-danger btn-sm del-crm" data-id="${r.id}"><i class="fa fa-trash"></i></button>` : ''}
                    </td>
                </tr>`;
            }
        }).join('');

        // Bind row clicks
        tbody.querySelectorAll('.crm-row').forEach(row => {
            row.addEventListener('click', e => {
                if (e.target.closest('button')) return;
                openCrmForm(row.dataset.crmid);
            });
        });
        tbody.querySelectorAll('.open-crm').forEach(btn =>
            btn.addEventListener('click', e => { e.stopPropagation(); openCrmForm(btn.dataset.id); }));
        tbody.querySelectorAll('.del-crm').forEach(btn =>
            btn.addEventListener('click', e => { e.stopPropagation(); deleteRecord(btn.dataset.id); }));
        tbody.querySelectorAll('.confirm-so').forEach(btn =>
            btn.addEventListener('click', e => { e.stopPropagation(); confirmSO(btn.dataset.id); }));
        tbody.querySelectorAll('.gen-invoice').forEach(btn =>
            btn.addEventListener('click', e => { e.stopPropagation(); generateInvoice(btn.dataset.id); }));

        document.getElementById('saleTbody')?.addEventListener('click', function (e) {
            const btn = e.target.closest('.print-so');
            if (btn) printSaleOrder(btn.dataset.id);
        });
    }

    // ── Pipeline View ──────────────────────────────────────────
    async function loadPipeline() {
        const board = document.getElementById('pipeline-board');
        board.innerHTML = '<div class="spinner"></div>';
        try {
            const [records, stages] = await Promise.all([
                rpc('/crm-portal/api/records', { record_type: 'opportunity' }),
                rpc('/crm-portal/api/stages')
            ]);
            state.stages = stages;

            board.innerHTML = stages.map(stage => {
                const stageCards = records.filter(r => r.stage_id === stage.id);
                return `
                <div class="pipeline-col">
                    <div class="pipeline-col-header">
                        <span>${escHtml(stage.name)}</span>
                        <span>${stageCards.length}</span>
                    </div>
                    ${stageCards.length ? stageCards.map(r => `
                        <div class="pipeline-card" data-id="${r.id}">
                            <div class="pc-name">${escHtml(r.name)}</div>
                            <div class="pc-partner">${escHtml(r.partner_name)}</div>
                            <div class="pc-rev">${formatMoney(r.expected_revenue, r.company_currency)}</div>
                            <div class="pc-prob">${r.probability}% probability</div>
                        </div>
                    `).join('') : '<div style="color:#aaa;font-size:.8rem;text-align:center;padding:10px">No records</div>'}
                </div>`;
            }).join('');

            board.querySelectorAll('.pipeline-card').forEach(card =>
                card.addEventListener('click', () => openCrmForm(card.dataset.id)));
        } catch(e) {
            toast('Failed to load pipeline: ' + e.message, 'error');
            board.innerHTML = '';
        }
    }

    // ── CRM Form Modal ─────────────────────────────────────────
    let soLinesState = {};   // { [soId]: [{ id, product_id, product_name, quantity, price_unit }] }
    let soLineIdCounter = -1;

    function initSoLinesState(r) {
        soLinesState = {};
        r.sale_orders.forEach(so => {
            soLinesState[so.id] = (so.lines || []).map(l => ({ ...l }));
        });
    }
    async function openCrmForm(id) {
        try {
            state.leadId = id
            const data = await rpc(`/crm-portal/api/record/${id}`);
            if (data.error) { toast(data.error, 'error'); return; }
            state.currentRecord = data;
            state.stages = data.stages;
            renderCrmForm(data);
            document.getElementById('crmModal').classList.add('open');
        } catch(e) {
            toast('Failed to load record: ' + e.message, 'error');
        }
    }

 

    async function getProductPrice(productId) {
        // const res = await fetch(`/api/product/${productId}`);
        const res = await rpc(`/api/product/info`, {
                    product_id: productId
                });
       
        const data = res;
        return data.price || 0;
    }

    function updateExpectedRevenue() {

        let total = 0;

        document.querySelectorAll('.so-total').forEach(el => {

            let value = el.textContent || '0';

            // Remove currency symbols, commas, spaces, etc.
            value = value.replace(/[^\d.-]/g, '');

            total += parseFloat(value) || 0;
        });

        const revenueInput = document.getElementById('f-rev');
        const lineSumTotal = document.getElementById('lineSumTotal');
        

        if (revenueInput) {
            revenueInput.value = total.toFixed(2);
            lineSumTotal.textContent = formatMoney(total, company_currency_symbol);
        }
    }

    function recalculateLine(lineId) {
        const qty = parseFloat(
            document.querySelector(`.so-unit[data-line="${lineId}"]`).value || 0
        );

        const price = parseFloat(
            document.querySelector(`.so-amount[data-line="${lineId}"]`).value || 0
        );

        const total = qty * price;

        document.querySelector(
            `.so-total[data-line="${lineId}"]`
        ).textContent = formatMoney(total, company_currency_symbol);
        updateExpectedRevenue();
    }

    function getSaleOrderLineRow(lineId, products) {
        return `
            <tr data-line="${lineId}">
                <td>New</td>
                <td>${soBadge('draft')}</td>
                <td>
                    <div class="form-group">
                        <select class="so-product" data-line="${lineId}">
                            <option value="">Select Product</option>
                            ${products.map(pro => `
                                <option value="${pro.id}">
                                    ${escHtml(pro.name)}
                                </option>
                            `).join('')}
                        </select>
                    </div>
                </td>
                <td>
                    <div class="form-group">
                        <input
                            type="number"
                            min="1"
                            value="1"
                            class="so-unit"
                            data-line="${lineId}"
                        />
                    </div>
                </td>

                <td>
                    <div class="form-group">
                        <input
                            type="number"
                            min="0"
                            value="0"
                            class="so-amount"
                            data-line="${lineId}"
                        />
                    </div>
                </td>

                <td>
                    <span class="so-total" data-line="${lineId}">
                        ${formatMoney(0)}
                    </span>
                </td>
                <td>
                    <button
                        class="btn btn-success btn-sm confirm-so"
                        data-id="${lineId}">
                        <i class="fa fa-check"></i> Confirm
                    </button>
                </td>
                <td>
                    <button
                        class="btn btn-warning btn-sm delete-so"
                        data-id="${lineId}">
                        <i class="fa fa-trash"></i>
                    </button>
                </td>
            </tr>
        `;
    } 
    
    function removePointer(){
        document.getElementById('dynamicPointer')?.remove();
    }

    function showPointer(target, message = 'Click here') {
        // Accept either an element or an element ID
        const element = typeof target === 'string'
            ? document.getElementById(target)
            : target;
        if (!element) {
            console.warn('Pointer target not found:', target);
            return;
        }
        // Remove existing pointer
        document.getElementById('dynamicPointer')?.remove();

        // Highlight target
        element.classList.add('pointer-target-highlight');
        // Create pointer
        const pointer = document.createElement('div');
        pointer.id = 'dynamicPointer';
        pointer.innerHTML = `
            <div class="pointer-hand">☝️</div>
            <div class="pointer-message">${message}</div>
        `;
        document.body.appendChild(pointer);
        // Scroll target into view
        element.scrollIntoView({
            behavior: 'smooth',
            block: 'center'
        });

        // Position pointer after scrolling
        setTimeout(() => {
            const rect = element.getBoundingClientRect();

            pointer.style.top = `${rect.bottom + window.scrollY + 8}px`;
            pointer.style.left = `${rect.left + window.scrollX + (rect.width / 2)}px`;
            pointer.style.transform = 'translateX(-50%)';
        }, 300);

        // Remove after 8 seconds
        setTimeout(() => {
            pointer.remove();
            element.classList.remove('pointer-target-highlight');
        }, 8000);
    }

    function validateSaleOrderLines() {

        const rows = document.querySelectorAll('#saleTbody tr');

        for (const row of rows) {

            const product = row.querySelector('select');
            const qty = row.querySelector('.so-unit');
            const amount = row.querySelector('.so-amount');

            const productId = product?.value;
            const quantity = parseFloat(qty?.value || 0);
            const price = parseFloat(amount?.value || 0);
            if (!state.saleOrderId) {
                // if user attempted to add line item but the sale order has not been created
                console.log("Hi 1")

                if (productId){ 
                    console.log("Hi")

                    product?.focus(); 
                    toast(
                            'You entered a product line but the Lead has no sale quotation. Click the Create Quotation button.',
                            'error'
                        );
                    const button = document.querySelector('.createQuotationClass');
                        showPointer(
                            button,
                            'Click here to create quotation'
                        ); 
                        return false;
                }
            }else{
                 if (!productId) { 
                    product?.focus();
                    toast('You enter', 'error');
                    return false;
                 }
             
                if (quantity <= 0) {
                    toast('Quantity must be greater than zero.', 'error');
                    qty?.focus();
                    return false;
                }

                if (price <= 0) {
                    toast('Amount must be greater than zero.', 'error');
                    amount?.focus();
                    return false;
                }
            }
        }

        return true;
    }


    async function printSaleOrder(orderId) {
        orderId = orderId || state.saleOrderId;
        if (!orderId) {
            toast('No sale order to print. Save the lines first.', 'error');
            return;
        }

        let so;
        try {
            so = await rpc(`/crm-portal/api/sale-order/${orderId}`, {});
        } catch (e) {
            toast(e.message, 'error');
            return;
        }
        if (so.error) {
            toast(so.error, 'error');
            return;
        }

        const money = (n) => {
            const v = Number(n || 0).toLocaleString(undefined, {
                minimumFractionDigits: 2, maximumFractionDigits: 2,
            });
            return so.currency_position === 'after'
                ? `${v} ${so.currency_symbol}`
                : `${so.currency_symbol} ${v}`;
        };
        const nl2br = (t) => escHtml(t || '').replace(/\n/g, '<br>');

        const rows = so.lines.map((l, i) => `
            <tr>
                <td>${i + 1}</td>
                <td>${escHtml(l.name)}</td>
                <td class="r">${l.qty} ${escHtml(l.uom)}</td>
                <td class="r">${money(l.price_unit)}</td>
                <td class="r">${l.discount ? l.discount + '%' : ''}</td>
                <td>${escHtml(l.taxes)}</td>
                <td class="r">${money(l.subtotal)}</td>
            </tr>`).join('');

        const html = `<!DOCTYPE html>
            <html>
            <head>
            <meta charset="utf-8">
            <title>${escHtml(so.name)}</title>
            <style>
                @page { size: A4; margin: 15mm; }
                * { box-sizing: border-box; }
                body { font-family: Arial, Helvetica, sans-serif; font-size: 12px; color: #222; }
                h1 { font-size: 20px; margin: 0 0 4px; }
                .top { display: flex; justify-content: space-between; margin-bottom: 20px; }
                .box { width: 48%; line-height: 1.5; }
                .meta { display: flex; gap: 30px; margin: 15px 0; padding: 10px 0;
                        border-top: 1px solid #ccc; border-bottom: 1px solid #ccc; }
                .meta div span { display: block; color: #777; font-size: 10px; text-transform: uppercase; }
                table { width: 100%; border-collapse: collapse; margin-top: 10px; }
                th { background: #f0f0f0; text-align: left; }
                th, td { padding: 6px 8px; border-bottom: 1px solid #ddd; vertical-align: top; }
                .r { text-align: right; }
                .totals { width: 280px; margin: 15px 0 0 auto; }
                .totals td { border: 0; padding: 4px 8px; }
                .totals tr.grand td { border-top: 2px solid #222; font-weight: bold; font-size: 14px; }
                .note { margin-top: 25px; color: #555; }
                tr { page-break-inside: avoid; }
            </style>
            </head>
            <body>
                <div class="top">
                    
                    <div class="box">
                        <h1>${escHtml(so.company)}</h1>
                        ${nl2br(so.company_address)}
                    </div>
                    <div class="box" style="text-align:center">
                        <a class=""><img alt="Odoo Community Association" height="80px" width="80px" src="${so.company_logo}" /></a>
                    </div>

                    <div class="box" style="text-align:right">
                        <h1>${so.state === 'sale' ? 'Sales Order' : 'Quotation'} ${escHtml(so.name)}</h1>
                    </div>
                </div>

                <div class="box">
                    <strong>${escHtml(so.customer)}</strong><br>
                    ${nl2br(so.customer_address)}<br>
                    ${escHtml(so.customer_email)} ${escHtml(so.customer_phone)}
                </div>

                <div class="meta">
                    <div><span>Date</span>${escHtml(so.date_order)}</div>
                    ${so.validity_date ? `<div><span>Expiration</span>${escHtml(so.validity_date)}</div>` : ''}
                    <div><span>Salesperson</span>${escHtml(so.salesperson)}</div>
                </div>

                <table>
                    <thead>
                        <tr>
                            <th>#</th><th>Description</th><th class="r">Qty</th>
                            <th class="r">Unit Price</th><th class="r">Disc.</th>
                            <th>Taxes</th><th class="r">Amount</th>
                        </tr>
                    </thead>
                    <tbody>${rows}</tbody>
                </table>

                <table class="totals">
                    <tr><td>Subtotal</td><td class="r">${money(so.amount_untaxed)}</td></tr>
                    <tr><td>Taxes</td><td class="r">${money(so.amount_tax)}</td></tr>
                    <tr class="grand"><td>Total</td><td class="r">${money(so.amount_total)}</td></tr>
                </table>

                ${so.note ? `<div class="note">${nl2br(so.note)}</div>` : ''}
            </body>
        </html>`;

        // Print through a hidden iframe (avoids popup blockers)
        const iframe = document.createElement('iframe');
        iframe.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;';
        document.body.appendChild(iframe);

        iframe.onload = () => {
            const win = iframe.contentWindow;
            win.focus();
            win.print();
            // clean up after the print dialog closes
            setTimeout(() => iframe.remove(), 1000);
        };
        iframe.srcdoc = html;
    }
    function generateSolineTable(r) {
        const products = r.product_ids || r.so_artifacts?.[0]?.product_ids || [];

        const rowHtml = (tempId) => `
            <tr data-line="${tempId}" data-new="1">
                <td>New</td>
                <td>${soBadge('draft')}</td>
                <td>
                    <div class="form-group">
                        <select class="so-product" data-line="${tempId}">
                            <option value="">-- Select Product --</option>
                            ${products.map(pro =>
                                `<option value="${pro.id}">${escHtml(pro.name)}</option>`
                            ).join('')}
                        </select>
                    </div>
                </td>
                <td>
                    <div class="form-group">
                        <input type="number" min="1" value="1"
                            class="so-unit" data-line="${tempId}"/>
                    </div>
                </td>
                <td>
                    <div class="form-group">
                        <input type="number" min="0" value="0"
                            class="so-amount" data-line="${tempId}"/>
                    </div>
                </td>
                <td>
                    <span class="so-total" data-line="${tempId}">
                        ${formatMoney(0, r.company_currency)}
                    </span>
                </td>
                <td></td>
                <td>
                    <button class="btn btn-warning btn-sm delete-so" data-id="${tempId}">
                        <i class="fa fa-trash"></i>
                    </button>
                </td>
            </tr>`;

        return `
            <table class="so-table">
                <thead>
                    <tr>
                        <th>Order</th>
                        <th>Status</th>
                        <th>Product</th>
                        <th>Qty</th>
                        <th>Unit Price</th>
                        <th>Total</th>
                        <th>Actions</th>
                        <th>Delete</th>
                    </tr>
                </thead>
                <tbody id="saleTbody">
                    ${rowHtml('new_' + Date.now())}
                </tbody>
            </table>`;
    }

   function showLeadCompletionPointer() {
        const convertOpportunity = document.querySelector('#convertToOpportunity');
        const confirmQuotationClass = document.querySelector('.confirmQuotationClass');

        if (convertOpportunity) {
            showPointer(convertOpportunity, 'Click here');

            convertOpportunity.addEventListener('click', () => {
                removePointer();
            });
        }

        if (state.saleOrderStatus === 'draft') {
            showPointer(confirmQuotationClass, 'Click to confirm SO');

            confirmQuotationClass.addEventListener('click', () => {
                removePointer();
            });
        }
    }
    
    async function renderCrmForm(r) {
        // /crm-portal/api/record/id
        const isEditable = !r.is_won;
        const dis = isEditable ? '' : 'disabled';

        document.getElementById("user-name").textContent = r.user_name
        state.lenSaleLine = r.orderLinesLength
        // Stage options
        const stageOpts = r.stages.map(s =>
            `<option value="${s.id}" ${s.id === r.stage_id ? 'selected' : ''}>${escHtml(s.name)}</option>`
        ).join('');

        //SET DEFAULT
        state.leadType = r.type

        // Partner options
        const customers = await rpc('/crm-portal/api/partners');
        console.log('THHHHEEE ', customers)
        const customerOpts = customers.map(s => `<option value="${s.id}" data-address="${s.address}">${escHtml(s.name)}</option>`).join('');
        const assigns = await rpc('/crm-portal/api/users');
        const assignOpt = assigns.map(s => `<option value="${s.id}">${escHtml(s.name)}</option>`).join('');
        const currencies = await rpc('/crm-portal/api/currency');
        const currenciesOpt = currencies.map(s => `<option value="${s.id}">${escHtml(s.name)}</option>`).join('');
        
        const partnerOpts = `<option value="">-- Select Customer --</option>` +
            (r.partner_id ? `<option value="${r.partner_id}" data-address="${r.street}" selected>${escHtml(r.partner_name)}</option> ${customerOpts}` : customerOpts);
        
        const assignOpts = `<option value="">-- Select --</option>` +
            (r.assign_id ? `<option value="${r.assign_id}" selected>${escHtml(r.assign_name)}</option> ${assignOpt}` : assignOpt);
        const currenciesOpts = `<option value="">-- Select --</option>` +
            (r.currency_id ? `<option value="${r.currency_id}" selected>${escHtml(r.currency_name)}</option> ${currenciesOpt}` : currencies.map(s => s.name === 'NGN' ? `<option value="${s.id}" selected>${escHtml(s.name)}</option>`: `<option value="${s.id}">${escHtml(s.name)}</option>`).join(''));
        
        // Sale orders table
        console.log('sooo', r.sale_orders);
        state.saleOrderStatus = r.sale_order_status
        console.log('State na ==> ', state,  r.sale_order_status);

        const soHtml = r.sale_orders.length ? `
        <table class="so-table">
            <thead>
                <tr>
                    <th>Order</th>
                    <th>Status</th>
                    <th>Product</th>
                    <th>Unit</th>
                    <th>Amount</th>
                    <th>Total</th>
                    <th>Actions</th>
                    <th>Delete</th>
                </tr>
            </thead>
            <tbody id="saleTbody"> 

                ${r.sale_orders.map(so => `
                    <tr data-line="${so.id}">
                        <td>${so.name}</td>
                        <td>${soBadge(so.state)}</td>
                        <td>    
                            <div class="form-group">
                                <select id="${so.product_id}" data-line="${so.id}" ${so.state != 'draft' ? 'disabled' : ''}>
                                    ${so.product_ids.map(pro => 
                                        `<option value="${pro.id}" ${pro.id === so.product_id ? 'selected' : ''}>
                                            ${escHtml(pro.name)}
                                        </option>`).join('')
                                    }
                                </select>
                            </div>
                        </td>
                        <td>
                            <div class="form-group">
                                <input
                                    type="number"
                                    min="1"
                                    value="${so.product_uom_qty || 1}"
                                    class="so-unit"
                                    data-line="${so.id}"
                                    ${so.state != 'draft' ? 'disabled' : ''}
                                />
                            </div>
                        </td>
                        <td>
                            <div class="form-group">
                                <input
                                    type="number"
                                    min="0"
                                    value="${so.price_unit || 0}"
                                    class="so-amount"
                                    data-line="${so.id}"
                                    ${so.state != 'draft' ? 'disabled' : ''}
                                />
                            </div>
                        </td>
                        <td>
                            <span
                                class="so-total"
                                data-line="${so.id}"
                            >
                                ${formatMoney(so.price_total, r.company_currency)}
                            </span>
                        </td>
                        <td>
                            ${so.state === 'draft' ? `<button class="btn btn-success btn-sm confirm-so d-none" data-id="${so.id}"><i class="fa fa-check"></i> Confirm</button>` : ''}
                            ${so.state === 'sale' ? `<button class="btn btn-info btn-sm gen-invoice" data-id="${so.id}"><i class="fa fa-file-invoice"></i> Invoice</button>` : ''}
                        </td>
                        <td>
                            ${so.state === 'draft' ? `<button class="btn btn-warning btn-sm delete-so" data-id="${so.id}"><i class="fa fa-trash"></i></button>` : ''}
                        </td>
                    </tr>`).join('')
                } 
            </tbody>
        </table>` : r.type === 'opportunity' ? generateSolineTable(r) : '';
        //  '<p style="color:#aaa;font-size:.83rem">No sales orders linked.</p>';

        document.getElementById('modal-form-body').innerHTML = `
            <div class="form-grid">
                <div class="form-group full">
                    <label>Name / Title *</label>
                    <input id="f-name" value="${escHtml(r.name)}" ${dis} placeholder="Opportunity name"/>
                </div>
                <div class="form-group">
                    <label>Stage</label>
                    <select id="f-stage" ${dis}>${stageOpts}</select>
                </div>
                <div class="form-group">
                    <label>Probability (%)</label>
                    <input id="f-prob" type="number" min="0" max="100" value="${r.probability}" ${dis}/>
                </div>
                <div class="form-group">
                    <label>Expected Revenue</label>
                    <input id="f-rev" type="number" min="0" value="${r.expected_revenue}" ${dis}/>
                </div>
                <div class="form-group">
                    <label>Expected Close Date</label>
                    <input id="f-deadline" type="date" value="${r.date_deadline}" ${dis}/>
                </div>
                <div class="form-group full" style="border-top:1px solid #eee;padding-top:10px;margin-top:4px">
                    <label>Customer</label>
                    <select id="f-partner" ${dis}>${partnerOpts}</select>
                    <small style="color:#888">Can't find customer? Select empty and Fill fields below</small>
                </div>
                <div class="form-group full" style="border-top:1px solid #eee;padding-top:10px;margin-top:4px">


                <div id="new_customer_div" class="new_customer_div ${r.partner_id ? 'd-none' : ''}">
                    <div class="new-customer-header">
                        <div>
                            <div class="new-customer-title">
                                <i class="fa fa-user-plus"></i>
                                New Customer
                            </div>
                            <div class="new-customer-subtitle">
                                Enter the customer details below
                            </div>
                        </div>
                    </div>

                    <div class="new-customer-fields">

                        <!-- Customer Name -->
                        <div class="form-group customer-name">
                            <label for="f-partner-name">
                                Customer Name <span>*</span>
                            </label> 
                            <input class="form-control" id="f-partner-name" value="${escHtml(r.partner_name_manual)}" ${dis} placeholder="If not in list"/>
                        </div>

                        <!-- Email -->
                        <div class="form-group">
                            <label for="f-email">
                                Email
                            </label>
                             <input id="f-email" type="email" value="${escHtml(r.email_from)}" ${dis} placeholder="customer@gmail.com"/>
                        </div>

                        <!-- Phone -->
                        <div class="form-group">
                            <label for="f-phone">
                                Phone
                            </label>
                             <input type="tel" id="f-phone" value="${escHtml(r.phone)}" ${dis} placeholder="+234 801 234 5678"/>
                            
                        </div>

                        <!-- Address -->
                        <div class="form-group customer-address">
                            <label for="f-street">Address</label>
                            <input id="f-street" value="${escHtml(r.street)}" ${dis} placeholder="Enter street address"/>
                        </div> 
                    </div>
                </div>
                 
                 
                <div class="form-group full" style="border-top:1px solid #eee;padding-top:10px;margin-top:4px">
                    <label>Assign</label>
                    <select id="f-assign">${assignOpts}</select>
                </div>
                <div class="form-group full" style="border-top:1px solid #eee;padding-top:10px;margin-top:4px">
                    <label>Currency</label>
                    <select id="f-currency">${currenciesOpts}</select>
                </div>
                
                <div class="form-group full">
                    <label>Additional Notes</label>
                    <textarea id="f-desc" ${dis}>${stripHtml(r.description)}</textarea>
                </div>
            </div>

            ${r.type === 'opportunity' ? `
                <div style="margin-top:18px;border-top:1px solid #eee;padding-top:14px">
                    <h4 style="font-size:.9rem;margin-bottom:8px;color:var(--primary)">
                        <i class="fa fa-shopping-cart"></i> Sales Orders
                    </h4> 
                    ${soHtml} 
                    <table>
                        <thead>
                            <tr class="total_line">
                                <th class="dot-line-white">----------------------</th>
                                <th class="dot-line-white">----------------------</th>
                                <th class="dot-line-white">----------------------</th>
                                <th class="dot-line-white">---------------</th>
                                <th>Total</th>
                                <th>
                                    <span id="lineSumTotal">
                                        ${formatMoney(r.amount_total, r.company_currency)}
                                    </span>
                                </th>
                                <th></th>
                                <th></th>
                            </tr>
                        </thead>
                    </table>

                    ${r.sale_order_status === 'draft' ? `
                        <button id="addSaleLine" class="btn btn-primary btn-sm">
                            <i class="fa fa-plus"></i> Add Line
                        </button>
                    ` : ''}
                </div>
            ` : ''}
            </div>
        `;
        
        
        // Modal footer buttons
        const footer = document.getElementById('modal-footer');
        footer.innerHTML = '';


        // Always show Close
        addBtn(footer, 'Close', 'btn-secondary', () => closeModal());

        if (r.type === 'lead') {
            addBtn(footer, '<i class="fa fa-arrow-up" id="convertToOpportunity"></i> Convert to Opportunity', 'btn-warning', () => convertOpportunity(r.id));
        } 
        if (r.sale_orders.length > 0){
            // used to update the saleorder to the state
            state.saleOrderId = r.sale_orderId;
            // if (state.saleOrderId) {
            addBtn(footer, '<i class="fa fa-print"></i> Print', 'btn-outline',
                    () => printSaleOrder(state.saleOrderId));
            // }
        }
        if (!r.is_won && isEditable) {
            if (r.sale_order_status === 'sale') {
                console.log('Sale is confirmed')
                addBtn(footer, '<i class="fa fa-trophy"></i> Mark Won', 'btn-success', () => markWon(r.id));
            }
            else{
                addBtn(footer, '<i class="fa fa-times-circle"></i> Mark Lost', 'btn-danger', () => markLost(r.id));
                addBtn(footer, '<i class="fa fa-save"></i> Save', 'btn-primary', () => saveRecord(r.id));
            }
            
            if (r.type === 'opportunity') {
                addBtn(footer, '<i class="fa fa-arrow-down"></i> Cancel Opportunity', 'btn-danger', () => cancelOpportunity(r.id));
                console.log('Other status ', r.sale_order_status)
                if (r.sale_orders.length === 0) {
                    addBtn(
                        footer,
                        '<i class="fa fa-file-text"></i> Create Quotation',
                        'btn-info createQuotationClass',
                        () => createQuotation(r.id)
                    );
                
                } else if (r.sale_order_status === 'draft' || r.sale_order_status === 'cancel' || r.sale_order_status === 'sent') {
                    addBtn(
                        footer,
                        '<i class="fa fa-check"></i> Confirm',
                        'btn-success confirmQuotationClass',
                        () => confirmSO(r.sale_orderId)
                    );
                }
                // () => confirmSO(state.saleOrderId)
                if (r.sale_order_status !== 'cancel'){
                    addBtn(
                            footer,
                            '<i class="fa fa-times"></i> Cancel SO',
                            'btn-danger cancelQuotationClass',
                            () => cancelSO(r.sale_orderId)
                        );
                    }

                // else if (r.sale_order_status === 'sale'){
                //     addBtn(footer, '<i class="fa fa-trophy"></i> Mark Won', 'btn-success', () => markWon(r.id));
                //     addBtn(footer, '<i class="fa fa-times-circle"></i> Mark Lost', 'btn-danger', () => markLost(r.id));
                // }
            }
        }
        
        showLeadCompletionPointer()
         
        addBtn(footer, '<i class="fa fa-phone"></i> Call', 'btn-outline', () => logCall(r.id));
        addBtn(footer, '<i class="fa fa-comment"></i> SMS', 'btn-outline', () => openSmsModal(r.id));

        // Bind SO actions within the modal
        footer.closest('.modal').querySelectorAll('.confirm-so').forEach(btn =>
            btn.addEventListener('click', () => confirmSO(btn.dataset.id)));

        footer.closest('.modal').querySelectorAll('.cancel-so').forEach(btn =>
            btn.addEventListener('click', () => cancelSO(btn.dataset.id)));

        footer.closest('.modal').querySelectorAll('.gen-invoice').forEach(btn =>
            btn.addEventListener('click', () => generateInvoice(btn.dataset.id)));

        document.getElementById('modal-title').textContent =
            (r.is_won ? '🏆 ' : '') + escHtml(r.name);
 

        document.getElementById('saleTbody')?.addEventListener('change', async function (e) {

            const productSelect = e.target.closest('.so-product');

            if (!productSelect) {
                return;
            }

            const lineId = productSelect.dataset.line;

            const qtyInput = document.querySelector(
                `.so-unit[data-line="${lineId}"]`
            );

            const amountInput = document.querySelector(
                `.so-amount[data-line="${lineId}"]`
            );

            qtyInput.value = '';
            amountInput.value = ''; 
            const price = await getProductPrice(productSelect.value);

            qtyInput.value = 1;
            amountInput.value = price;

            recalculateLine(lineId);
        });
        document.getElementById('saleTbody')?.addEventListener('input', function (e) {

            const row = e.target.closest('tr');

            if (!row) {
                return;
            }

            const lineId = row.dataset.line;

            if (
                e.target.classList.contains('so-unit') ||
                e.target.classList.contains('so-amount')
            ) {
                recalculateLine(lineId);
            }
        });

        document.getElementById('addSaleLine')?.addEventListener('click', function () {
        console.log('this is button to add line')
            const tbody = document.getElementById('saleTbody');

            const tempId = 'new_' + Date.now();

            tbody.insertAdjacentHTML(
                'beforeend',
                getSaleOrderLineRow(
                    tempId,
                    r.product_ids
                )
            );
        });

        document.getElementById('saleTbody')?.addEventListener('click', async function (e) {
            const deleteBtn = e.target.closest('.delete-so');
            if (deleteBtn) {
                const lineId = deleteBtn.dataset.id;
                const row = deleteBtn.closest('tr');
                if (String(lineId).startsWith('new_')) {
                    row.remove();
                    return;
                }
                await deleteSOLine(lineId);
                row.remove();
            }
        });


        document.getElementById('f-partner').addEventListener('change', function (e) {
            document.getElementById('f-partner-name').value = this.options[this.selectedIndex].text;
            document.getElementById('f-street').value = this.options[this.selectedIndex].dataset.address;
            let fpartnername = document.querySelector('#f-partner-name');
            let fpartnerphone = document.querySelector('#f-phone');
            let fpartneremail = document.querySelector('#f-email');
            let fpartnerstreet = document.querySelector('#f-street');
            let newCustomerDiv = document.querySelector('.new_customer_div');

            if (e.target.value) {
                console.log("Partner selected to hide other fields")
                
                // Clear new customer fields
                if (fpartnername) fpartnername.value = '';
                if (fpartnerphone) fpartnerphone.value = '';
                if (fpartneremail) fpartneremail.value = '';
                if (fpartnerstreet) fpartnerstreet.value = '';
                // newCustomerDiv?.style.setProperty('display', 'none', 'important');
                $('#new_customer_div').addClass('d-none');

            }
            else{
                console.log("No Partner selected")
                $('#new_customer_div').removeClass('d-none');
                // newCustomerDiv?.style.setProperty('display', 'block', 'important');
            }
        });
        
    
    }

    // Handle customer selection
    function toggleNewCustomer() {
        const partnerId = $('#f-partner').val();
        const newCustomerDiv = document.querySelector('.new_customer_div');

        if (partnerId) {
            // Hide new customer section
            newCustomerDiv.classList.add('hidden');

            // Clear all fields and remove required attributes
            newCustomerDiv.querySelectorAll('input, select, textarea').forEach(field => {
                field.value = '';
                field.required = false;
                field.removeAttribute('required');
            });

        } else {
            // Show new customer section
            newCustomerDiv.classList.remove('hidden');
        }
    }

    function stripHtml(html) {
        const div = document.createElement('div');
        div.innerHTML = html || '';
        return div.textContent || div.innerText || '';
    }

    
    async function createQuotation(crmId) {
        try {
            validateSaleOrderLines()
            const sale_order_lines = getSaleOrderLines();
            const res = await rpc(`/crm-portal/api/action/create_quotation/${crmId}`, {sale_order_lines});
            if (res.error) { 
                toast(res.error, 'error'); 
                return; 
            }
            toast(`Quotation ${res.sale_order_name} created!`, 'info');
            // Reload form to show the new SO
            openCrmForm(crmId);
        } catch(e) { toast(e.message, 'error'); }
    }

    

    async function deleteSOLine(lineId, leadId) {
        const res = await rpc(`/api/sale-order-line/delete/${lineId}`);
        if (res.error) { toast(res.error, 'error'); return; }
        toast('Record deleted');
        // closeModal();
        reloadCurrentView();
    }

    function addBtn(container, html, cls, handler) {
        const btn = document.createElement('button');
        btn.className = `btn ${cls}`;
        btn.innerHTML = html;
        btn.addEventListener('click', handler);
        container.appendChild(btn);
    }

    function closeModal() {
        document.getElementById('crmModal').classList.remove('open');
        state.currentRecord = null;
    }

    function getSaleOrderLines() {

        const rows = document.querySelectorAll('#saleTbody tr');

        const lines = [];

        rows.forEach(row => {

            const lineId = row.dataset.line;

            const productSelect = row.querySelector('select');

            const qtyInput = row.querySelector('.so-unit');

            const amountInput = row.querySelector('.so-amount');

            if (!productSelect || !productSelect.value) {
                return;
            }

            lines.push({
                id: lineId,
                product_id: parseInt(productSelect.value),
                product_uom_qty: parseFloat(qtyInput?.value || 0),
                price_unit: parseFloat(amountInput?.value || 0),
            });
        });

        return lines;
    }

    async function saveRecord(id) {
        if (!validateSaleOrderLines()) {
            return;
        }
        const vals = {
            name: document.getElementById('f-name').value.trim(),
            stage_id: parseInt(document.getElementById('f-stage').value) || false,
            probability: parseFloat(document.getElementById('f-prob').value) || 0,
            expected_revenue: parseFloat(document.getElementById('f-rev').value) || 0,
            date_deadline: document.getElementById('f-deadline').value || false,
            partner_id: parseInt(document.getElementById('f-partner').value) || false,
            assigned_to: parseInt(document.getElementById('f-assign').value) || false,
            partner_name: document.getElementById('f-partner-name').value.trim(),
            email_from: document.getElementById('f-email').value.trim(),
            phone: document.getElementById('f-phone').value.trim(),
            street: document.getElementById('f-street').value.trim(),
            description: document.getElementById('f-desc').value.trim(),
        };

        const sale_order_lines = getSaleOrderLines();
        const saleOrderId = state.saleOrderId
        console.log('This are sale order lines', sale_order_lines)
        console.log('This are  states', state)
        console.log('This are  saleOrderId', saleOrderId)
        // if (!saleOrderId){
        //     toast("Sale order ID not found to update", 'error'); }
        try {

            const res = await rpc(
                `/crm-portal/api/update/${id}`,
                {
                    vals,
                    sale_order_lines, 
                    saleOrderId
                    
                }
            );

            if (res.error) {
                toast(res.error, 'error');
                return;
            }

            toast('Record saved successfully');
            closeModal();
            reloadCurrentView();
        } catch (e) {
            toast(e.message, 'error');
        }
    }

    async function deleteRecord(id) {
        if (!confirm('Delete this record? This cannot be undone.')) return;
        try {
            const res = await rpc(`/crm-portal/api/delete/${id}`);
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Record deleted');
            reloadCurrentView();
        } catch(e) { toast(e.message, 'error'); }
    }

    async function convertOpportunity(id) {
        try {
            const res = await rpc(`/crm-portal/api/action/convert_opportunity/${id}`);
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Converted to Opportunity!', 'info');
            closeModal();
            reloadCurrentView();
        } catch(e) { toast(e.message, 'error'); }
    }

    async function cancelOpportunity(id) {
        try {
            const res = await rpc(`/crm-portal/api/action/cancel_opportunity/${id}`);
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Cancelled to Opportunity!', 'info');
            closeModal();
            reloadCurrentView();
        } catch(e) { toast(e.message, 'error'); }
    }

    async function markWon(id) {
        if (!confirm('Mark this opportunity as Won?')) return;
        try {
            const res = await rpc(`/crm-portal/api/action/mark_won/${id}`);
            if (res.error) { toast(res.error, 'error'); return; }
            if (state.saleOrderStatus !== 'sale') { toast('Ensure to confirm the sale order before marking as won ', 'error'); return; }

            toast('🏆 Marked as Won!', 'success');
            closeModal();
            reloadCurrentView();
        } catch(e) { toast(e.message, 'error'); }
    }

    async function markLost(id) {
        if (!confirm('Mark this opportunity as Lost?')) return;
        try {
            const res = await rpc(`/crm-portal/api/action/mark_lost/${id}`);
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Marked as Lost', 'info');
            closeModal();
            reloadCurrentView();
        } catch(e) { toast(e.message, 'error'); }
    }
 

    async function confirmSO(soId) {
        console.log('what is confirm so ', state.saleOrderId)
        if (!confirm('Confirm this sale order?')) return;
        try {
            if (document.querySelectorAll('#saleTbody tr').length > state.lenSaleLine){
                toast('You need to save the newly added lines first', 'error')
                return false;
            }
            // saveRecord(crmId)
            const res = await rpc(`/crm-portal/api/action/confirm_quotation/${soId}`);
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Sale order confirmed!', 'success');
            // if (crmId) openCrmForm(crmId);
            // else reloadCurrentView(), closeModal();
            const crmId = state.leadId
            if (crmId) {
                openCrmForm(crmId);
            } else {
                reloadCurrentView();
                closeModal();
            }
        } catch(e) { toast(e.message, 'error'); }
    }

    async function cancelSO(soId) {
        // /crm-portal/api/action/cancel_quotation/<int:sale_order_id>
        console.log('what is confirm so ', soId, state.saleOrderId)

        // if (!confirm('Cancel this sale order?')) return;
        // try {
            const res = await rpc(`/crm-portal/api/action/cancel_quotation/${state.saleOrderId}`);
            console.log('what is confirm so 3333', soId, state.saleOrderId)

            const crmId = state.leadId
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Sale order cancelled!', 'success');
            if (crmId) openCrmForm(crmId);
            else reloadCurrentView();
        // } catch(e) { toast(e.message, 'error'); }
    }

    async function generateInvoice(soId) {
        if (!confirm('Generate invoice for this sale order?')) return;
        try {
            const res = await rpc(`/crm-portal/api/action/generate_invoice/${soId}`);
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Invoice generated!', 'success');
        } catch(e) { toast(e.message, 'error'); }
    }

    async function logCall(id) {
        try {
            const res = await rpc(`/crm-portal/api/action/log_call/${id}`);
            if (res.error) { toast(res.error, 'error'); return; }
            if (res.phone) window.location.href = `tel:${res.phone}`;
            toast(`Call logged to ${res.phone || 'unknown'}`, 'info');
        } catch(e) { toast(e.message, 'error'); }
    }

    function openSmsModal(id) {
        document.getElementById('sms-record-id').value = id;
        document.getElementById('sms-message').value = '';
        document.getElementById('smsModal').classList.add('open');
    }

    async function sendSms() {
        const id      = document.getElementById('sms-record-id').value;
        const message = document.getElementById('sms-message').value.trim();
        if (!message) { toast('Enter a message', 'error'); return; }
        try {
            const res = await rpc(`/crm-portal/api/action/send_sms/${id}`, { message });
            if (res.error) { toast(res.error, 'error'); return; }
            toast(`SMS sent to ${res.phone}`, 'success');
            document.getElementById('smsModal').classList.remove('open');
        } catch(e) { toast(e.message, 'error'); }
    }

    function HideCustomerInfo() {
        const fpartnername = document.querySelector('#f-partner-name');
        const fpartnerphone = document.querySelector('#f-phone');
        const fpartneremail = document.querySelector('#f-email');
        const fpartnerstreet = document.querySelector('#f-street');
        const newCustomerDiv = document.querySelector('.new_customer_div');

        // Clear new customer fields
        if (fpartnername) fpartnername.value = '';
        if (fpartnerphone) fpartnerphone.value = '';
        if (fpartneremail) fpartneremail.value = '';
        if (fpartnerstreet) fpartnerstreet.value = '';

        // Hide new customer fields
        newCustomerDiv?.style.setProperty('display', 'none', 'important');
    }

    function showLeadCreationPointer() {
        const fname = document.querySelector('#f-name');
        const fpartner = document.querySelector('#f-partner');
        const fpartnername = document.querySelector('#f-partner-name');
        const fpartnerphone = document.querySelector('#f-phone');
        const fpartneremail = document.querySelector('#f-email');
        const fpartnerstreet = document.querySelector('#f-street');
        const fassign = document.querySelector('#f-assign');
        const createLeadBtn = document.querySelector('#createLead');
        const newCustomerDiv = document.querySelector('.new_customer_div');

        // 1. Lead Name
        if (!fname) return;

        showPointer(fname, 'Enter lead name');

        fname.addEventListener('input', (e) => {
            if (e.target.value.trim().length > 1) {
                removePointer();

                // 2. Customer
                showPointer(
                    fpartner,
                    'Select Customer or provide a new Customer'
                );
            }
        });

        // 3. Customer selected
        if (fpartner) {
            fpartner.addEventListener('change', (e) => {

                // Existing customer selected
                if (e.target.value) {

                    // Clear new customer fields
                    if (fpartnername) fpartnername.value = '';
                    if (fpartnerphone) fpartnerphone.value = '';
                    if (fpartneremail) fpartneremail.value = '';
                    if (fpartnerstreet) fpartnerstreet.value = '';

                    // Hide new customer fields
                    newCustomerDiv?.style.setProperty('display', 'none', 'important');

                    removePointer();

                    // 4. Assign To
                    showPointer(
                        fassign,
                        'Select who to assign this lead to'
                    );

                } else {

                    // No existing customer selected
                    // Show new customer fields
                    newCustomerDiv?.style.setProperty('display', 'block', 'important');

                    removePointer();

                    // Point to new customer name
                    showPointer(
                        fpartnername,
                        'Enter customer name'
                    );
                }
            });
        }

        // 4a. New customer name
        if (fpartnername) {
            fpartnername.addEventListener('input', (e) => {

                if (e.target.value.trim().length > 1) {
                    removePointer();

                    showPointer(
                        fpartneremail,
                        'Enter customer email'
                    );
                }
            });
        }

        // 4b. New customer email
        if (fpartneremail) {
            fpartneremail.addEventListener('input', (e) => {

                if (e.target.value.trim().length > 1) {
                    removePointer();

                    showPointer(
                        fpartnerphone,
                        'Enter customer phone'
                    );
                }
            });
        }

        // 4c. New customer phone
        if (fpartnerphone) {
            fpartnerphone.addEventListener('input', (e) => {

                if (e.target.value.trim().length > 1) {
                    removePointer();

                    showPointer(
                        fpartnerstreet,
                        'Enter customer address'
                    );
                }
            });
        }

        // 4d. New customer address
        if (fpartnerstreet) {
            fpartnerstreet.addEventListener('input', (e) => {

                if (e.target.value.trim().length > 1) {
                    removePointer();

                    showPointer(
                        fassign,
                        'Select who to assign this lead to'
                    );
                }
            });
        }

        // 5. Assigned user selected
        if (fassign) {
            fassign.addEventListener('change', (e) => {

                if (e.target.value) {
                    removePointer();

                    // 6. Create Lead
                    showPointer(
                        createLeadBtn,
                        'Click here to create lead'
                    );
                }
            });
        }

        // 7. Create Lead
        if (createLeadBtn) {
            createLeadBtn.addEventListener('click', () => {
                removePointer();
            });
        }
    }

    // ── Create New Record ──────────────────────────────────────
    async function openCreateForm() {
        document.getElementById('dynamicPointer')?.remove();

        const stages = await rpc('/crm-portal/api/stages');
        const stageOpts = stages.map(s => `<option value="${s.id}">${escHtml(s.name)}</option>`).join('');
        const customers = await rpc('/crm-portal/api/partners');
        const customerOpts = `
            <option value="">-- Select --</option>
            ${customers.map(s => `
                <option value="${s.id}">${escHtml(s.name)}</option>
            `).join('')}
        `;
        const assigns = await rpc('/crm-portal/api/users');
        const assignOpts = assigns.map(s => `<option value="${s.id}">${escHtml(s.name)}</option>`).join('');
        const currencies = await rpc('/crm-portal/api/currency');
        const currenciesOpts = currencies.map(s => `<option value="${s.id}">${escHtml(s.name)}</option>`).join('');
        const typeVal = state.activeMenu === 'leads' ? 'lead' : 'opportunity';

        document.getElementById('modal-title').textContent = 'New Record';
        document.getElementById('modal-form-body').innerHTML = `
            <div class="form-grid">
                <div class="form-group full">
                    <label>Name / Title *</label>
                    <input id="f-name" placeholder="Enter title"/>
                </div>
                <div class="form-group">
                    <label>Type</label>
                    <select id="f-type">
                        <option value="lead" ${typeVal==='lead'?'selected':''}>Lead</option>
                        <option value="opportunity" ${typeVal==='opportunity'?'selected':''}>Opportunity</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>Stage</label>
                    <select id="f-stage">${stageOpts}</select>
                </div>
                <div class="form-group">
                    <label>Probability (%)</label>
                    <input id="f-prob" type="number" min="0" max="100" value="10"/>
                </div>
                <div class="form-group">
                    <label>Expected Revenue</label>
                    <input id="f-rev" type="number" min="0" value="0"/>
                </div>
                <div class="form-group">
                    <label>Expected Close Date</label>
                    <input id="f-deadline" type="date"/>
                </div>
                <div class="form-group">
                    <label>Select Customer </label>
                    <select id="f-partner" class="searchable-select">${customerOpts}</select>
                </div>
                <div class="new_customer_div" id="new_customer_div">
                    <div class="new-customer-header">
                        <div>
                            <div class="new-customer-title">
                                <i class="fa fa-user-plus"></i>
                                New Customer
                            </div>
                            <div class="new-customer-subtitle">
                                Enter the customer details below
                            </div>
                        </div>
                    </div>

                    <div class="new-customer-fields">

                        <!-- Customer Name -->
                        <div class="form-group customer-name">
                            <label for="f-partner-name">
                                Customer Name <span>*</span>
                            </label>

                            <input
                                id="f-partner-name"
                                type="text"
                                class="form-control"
                                placeholder="Enter customer name"
                            />
                        </div>

                        <!-- Email -->
                        <div class="form-group">
                            <label for="f-email">
                                Email
                            </label>
                            <input
                                id="f-email"
                                type="email"
                                class="form-control"
                                placeholder="customer@email.com"
                            />
                        </div>

                        <!-- Phone -->
                        <div class="form-group">
                            <label for="f-phone">
                                Phone
                            </label>

                            <input
                                id="f-phone"
                                type="tel"
                                class="form-control"
                                placeholder="+234 801 234 5678"
                            />
                        </div>

                        <!-- Address -->
                        <div class="form-group customer-address">
                            <label for="f-street">
                                Address
                            </label>

                            <input
                                id="f-street"
                                type="text"
                                class="form-control"
                                placeholder="Enter street address"
                            />
                        </div> 
                    </div>
                </div>
                <div class="form-group full" style="border-top:1px solid #eee;padding-top:10px;margin-top:4px">
                    <label>Assign to</label>
                    <select id="f-assign" class="searchable-select" style="width:100%">
                        <option value="">Search user...</option>
                        ${assignOpts}
                    </select>
                </div>
                <div class="form-group full" style="border-top:1px solid #eee;padding-top:10px;margin-top:4px">
                    <label>Currency</label>
                    <select id="f-currency">${currenciesOpts}</select>
                </div>
                <div class="form-group full">
                    <label>Additional Notes</label>
                    <textarea id="f-desc" placeholder="Notes..."></textarea>
                </div>
            </div>`;

        const footer = document.getElementById('modal-footer');
        footer.innerHTML = '';
        addBtn(footer, 'Cancel', 'btn-secondary', closeModal);
        addBtn(footer, '<i class="fa fa-save" id="createLead"></i> Create', 'btn-primary', createRecord);

        document.getElementById('crmModal').classList.add('open');

        showLeadCreationPointer()

        // Initialize searchable user selection
        $('#f-assign').select2({
            placeholder: 'Search and select user...',
            allowClear: true,
            width: '100%',
            dropdownParent: $('#crmModal')
        });

        $('#f-partner').select2({
            placeholder: 'Search Customer...',
            allowClear: true,
            width: '50%',
            dropdownParent: $('#crmModal')
        });

        // Customer visibility handler
        function toggleNewCustomer() {
            const partnerId = $('#f-partner').val();
                console.log("Partner selected", partnerId)

            const $newCustomer = $('.new_customer_div');

            if (partnerId && partnerId !== '') {

                // Hide new customer section
                $newCustomer.stop(true, true).hide();

                // Clear all fields
                $newCustomer.find('input, select, textarea').each(function () {
                    $(this).val('');
                    $(this).prop('required', false);
                    $(this).removeAttr('required');
                });

            } else {

                // Show new customer section
                $newCustomer.stop(true, true).show();
            }
        }

        // Listen for customer changes
        $('#f-partner').on('change.select2', toggleNewCustomer);
        $('#f-partner').on('change', toggleNewCustomer);

        // Run when modal opens
        toggleNewCustomer();
        
    }

    async function createRecord() {
        const name = document.getElementById('f-name').value.trim();
        if (!name) { toast('Name is required', 'error'); return; }
        const vals = {
            name,
            type:             document.getElementById('f-type').value,
            stage_id:         parseInt(document.getElementById('f-stage').value) || false,
            partner_id:         parseInt(document.getElementById('f-partner').value) || false,
            assigned_to:         parseInt(document.getElementById('f-assign').value) || false,
            currency_id:         parseInt(document.getElementById('f-currency').value) || false,
            probability:      parseFloat(document.getElementById('f-prob').value) || 0,
            expected_revenue: parseFloat(document.getElementById('f-rev').value) || 0,
            date_deadline:    document.getElementById('f-deadline').value || false,
            partner_name:     document.getElementById('f-partner-name').value.trim(),
            email_from:       document.getElementById('f-email').value.trim(),
            phone:            document.getElementById('f-phone').value.trim(),
            street:           document.getElementById('f-street').value.trim(),
            description:      document.getElementById('f-desc').value.trim(),
        };
        try {
            const res = await rpc('/crm-portal/api/create', { vals });
            if (res.error) { toast(res.error, 'error'); return; }
            toast('Record created!', 'success');
            closeModal();
            reloadCurrentView();
        } catch(e) { toast(e.message, 'error'); }
    }

    // ── Helpers ────────────────────────────────────────────────
    function reloadCurrentView() {
        switchMenu(state.activeMenu);
    }

    // function formatMoney(v) {
    //     return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 }).format(v || 0);
    // }

    function formatMoney(amount, company_currency_symbol) {
        if (!company_currency_symbol) {
            company_currency_symbol = '₦ ';
        }

        return `${company_currency_symbol}${Number(amount || 0).toLocaleString(
            'en-US',
            {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2
            }
        )}`;
    }
    function escHtml(str) {
        return String(str || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    }

    function typeBadge(type, isWon, active) {
        if (isWon) return '<span class="badge badge-won">Won</span>';
        if (!active) return '<span class="badge badge-lost">Lost</span>';
        if (type === 'lead') return '<span class="badge badge-lead">Lead</span>';
        return '<span class="badge badge-opp">Opportunity</span>';
    }

    function soBadge(state) {
        const map = { draft:'badge-draft', sale:'badge-sale', done:'badge-done', cancel:'badge-lost' };
        const labels = { draft:'Draft', sale:'Confirmed', done:'Done', cancel:'Cancelled' };
        return `<span class="badge ${map[state]||'badge-draft'}">${labels[state]||state}</span>`;
    }

    // ── Filter ─────────────────────────────────────────────────
    function setupFilters() {
        document.getElementById('search-input').addEventListener('input', filterTable);
        document.getElementById('stage-filter').addEventListener('change', filterTable);
        document.getElementById('type-filter').addEventListener('change', filterTable);
    }

    async function populateStageFilter() {
        try {
            const stages = await rpc('/crm-portal/api/stages');
            const sel = document.getElementById('stage-filter');
            stages.forEach(s => {
                const opt = document.createElement('option');
                opt.value = s.name; opt.textContent = s.name;
                sel.appendChild(opt);
            });
        } catch(e) {}
    }

    function filterTable() {
        const q     = document.getElementById('search-input').value.toLowerCase();
        const stage = document.getElementById('stage-filter').value.toLowerCase();
        const type  = document.getElementById('type-filter').value.toLowerCase();
        document.querySelectorAll('#list-tbody tr').forEach(row => {
            const text = row.textContent.toLowerCase();
            const matchQ     = !q     || text.includes(q);
            const matchStage = !stage || text.includes(stage);
            const matchType  = !type  || text.includes(type);
            row.style.display = (matchQ && matchStage && matchType) ? '' : 'none';
        });
    }

    // ── Public API ─────────────────────────────────────────────
    return {
        init,
        openCreateForm,
        sendSms,
        closeModal: () => {
            document.getElementById('crmModal').classList.remove('open');
            document.getElementById('smsModal').classList.remove('open');
        },
        setupFilters,
        populateStageFilter,
    };
})();

document.addEventListener('DOMContentLoaded', () => {
    CRM.init();
    CRM.setupFilters();
    CRM.populateStageFilter();
});
