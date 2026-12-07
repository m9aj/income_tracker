let yearsSummary = { years: [], grand_totals: {}, available_years: [], current_year: new Date().getFullYear() };
let yearDetail = null;
let estDetail = null;
let activeTab = "history";
let historyPerson = "Combined";
let payPerson = "Combined";
let activeYear = new Date().getFullYear();
let estimatorYear = new Date().getFullYear();
let barChart = null;
let trendChart = null;
let editingTaxTable = null;
let ttFiling = "MFJ";
let editingRefunds = false;

function fmt(val) {
    const n = Number(val || 0);
    return (n < 0 ? "-$" : "$") + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function esc(str) {
    return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

async function loadYears() {
    const res = await fetch(`/api/years?person=${encodeURIComponent(historyPerson)}`);
    yearsSummary = await res.json();
    const curYr = yearsSummary.current_year || new Date().getFullYear();
    const avail = yearsSummary.available_years || [curYr];
    if (!avail.includes(activeYear)) {
        activeYear = avail[0];
    }

    const sel = document.getElementById("year-select");
    sel.innerHTML = avail.map(y => `<option value="${y}" ${y === activeYear ? "selected" : ""}>${y}</option>`).join("");

    const estSel = document.getElementById("est-year-select");
    const estYears = [curYr, curYr + 1];
    if (!estYears.includes(estimatorYear)) estimatorYear = curYr;
    estSel.innerHTML = estYears.map(y => `<option value="${y}" ${y === estimatorYear ? "selected" : ""}>${y}</option>`).join("");

    if (activeTab === "history") renderHistoryTab();
}

async function loadYearDetail() {
    const res = await fetch(`/api/year/${activeYear}`);
    yearDetail = await res.json();
    if (activeTab === "pay") renderPayTab();
}

async function loadEstimatorDetail() {
    const res = await fetch(`/api/year/${estimatorYear}`);
    estDetail = await res.json();
    if (activeTab === "estimator") renderEstimatorTab();
}

function renderHistoryTab() {
    const years = yearsSummary.years || [];
    const g = yearsSummary.grand_totals || {};
    document.getElementById("history-person-label").textContent = historyPerson;
    document.getElementById("history-refund-note").textContent =
        historyPerson === "Combined"
            ? "Includes household tax refunds / balances on Final Net"
            : historyPerson === "Self"
                ? "Includes refund only on Single filing years (2019); MFJ refunds shown in Combined"
                : "Spouse paychecks only; MFJ refunds shown in Combined";

    document.getElementById("history-kpi-strip").innerHTML = `
        <div class="stat-card"><div class="stat-label">Lifetime Gross</div><div class="stat-value">${fmt(g.gross)}</div></div>
        <div class="stat-card"><div class="stat-label">Lifetime Final Net</div><div class="stat-value pos">${fmt(g.final_net)}</div></div>
        <div class="stat-card"><div class="stat-label">Lifetime Taxes</div><div class="stat-value neg">${fmt(g.total_tax)}</div></div>
        <div class="stat-card"><div class="stat-label">Avg Earned %</div><div class="stat-value">${g.avg_earned_pct || 0}%</div></div>
        <div class="stat-card"><div class="stat-label">Total Roth</div><div class="stat-value">${fmt(g.roth)}</div></div>
        <div class="stat-card"><div class="stat-label">Total 401(k)</div><div class="stat-value">${fmt(g.pretax_401k)}</div></div>
        <div class="stat-card"><div class="stat-label">Total HSA</div><div class="stat-value">${fmt(g.hsa_total)}</div></div>
    `;

    const barCtx = document.getElementById("history-bar-chart").getContext("2d");
    if (barChart) barChart.destroy();
    barChart = new Chart(barCtx, {
        type: "bar",
        data: {
            labels: years.map(y => y.tax_year),
            datasets: [
                { label: "Gross", data: years.map(y => y.gross), backgroundColor: "#3a86f0", borderRadius: 6 },
                { label: "Final Net", data: years.map(y => y.final_net), backgroundColor: "#06d6a0", borderRadius: 6 },
                { label: "Taxes", data: years.map(y => y.total_tax), backgroundColor: "#ff5d8f", borderRadius: 6 },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { ticks: { color: "#8e9bb3" }, grid: { display: false } },
                y: { ticks: { color: "#8e9bb3" }, grid: { color: "rgba(255,255,255,0.06)" } },
            },
            plugins: { legend: { labels: { color: "#f1f3f9" } } },
        },
    });

    const trendCtx = document.getElementById("history-trend-chart").getContext("2d");
    if (trendChart) trendChart.destroy();
    trendChart = new Chart(trendCtx, {
        type: "line",
        data: {
            labels: years.map(y => y.tax_year),
            datasets: [
                { label: "Avg Monthly Net ($)", data: years.map(y => y.avg_monthly_net), borderColor: "#06d6a0", backgroundColor: "rgba(6,214,160,0.15)", yAxisID: "y", tension: 0.25 },
                { label: "Earned %", data: years.map(y => y.earned_pct), borderColor: "#ffb703", backgroundColor: "rgba(255,183,3,0.15)", yAxisID: "y1", tension: 0.25 },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { ticks: { color: "#8e9bb3" }, grid: { display: false } },
                y: { type: "linear", position: "left", ticks: { color: "#06d6a0" }, grid: { color: "rgba(255,255,255,0.06)" } },
                y1: { type: "linear", position: "right", ticks: { color: "#ffb703" }, grid: { drawOnChartArea: false } },
            },
            plugins: { legend: { labels: { color: "#f1f3f9" } } },
        },
    });

    const tbody = document.getElementById("history-tbody");
    if (years.length === 0) {
        tbody.innerHTML = `<tr><td colspan="11" class="empty-cell">No pay entries recorded for ${esc(historyPerson)}.</td></tr>`;
        return;
    }

    tbody.innerHTML = [...years].reverse().map(y => {
        const refundCell = y.refund_applies
            ? `<span class="${y.tax_refund >= 0 ? "pos" : "neg"}" title="${esc(y.refund_notes)}">${fmt(y.tax_refund)}</span>`
            : `<span class="refund-note">Joint</span>`;
        return `
            <tr class="clickable-row" onclick="selectYearFromHistory(${y.tax_year})">
                <td><strong>${y.tax_year}</strong></td>
                <td class="num">${fmt(y.gross)}</td>
                <td class="num">${fmt(y.net_pay)}</td>
                <td class="num">${refundCell}</td>
                <td class="num pos"><strong>${fmt(y.final_net)}</strong></td>
                <td class="num neg">${fmt(y.total_tax)}</td>
                <td class="num">${fmt(y.roth)}</td>
                <td class="num">${fmt(y.pretax_401k)}</td>
                <td class="num">${fmt(y.hsa_total)}</td>
                <td class="num">${y.earned_pct}%</td>
                <td class="num">${fmt(y.avg_monthly_net)}</td>
            </tr>
        `;
    }).join("");
}

function renderPayTab() {
    if (!yearDetail) return;
    const m = yearDetail.meta;
    const allEntries = yearDetail.entries || [];
    const entries = payPerson === "Combined"
        ? allEntries
        : allEntries.filter(e => (e.person || "Self") === payPerson);
    const others = yearDetail.other_income || [];

    const filing = m.filing_status || "MFJ";
    const refundApplies = (payPerson === "Combined") || (payPerson === "Self" && filing === "Single");

    document.getElementById("pay-refund-note").textContent = refundApplies
        ? (m.notes ? `Filing: ${filing} · ${m.notes}` : `Filing: ${filing}`)
        : `MFJ household refunds & interest are tracked under Combined`;

    const sum = k => entries.reduce((s, e) => s + Number(e[k] || 0), 0);
    const gross = sum("gross");
    const netPay = sum("net");
    const totalTax = sum("total_tax");
    const roth = sum("roth");
    const k401 = sum("pretax_401k");
    const hsa = sum("hsa_employee") + sum("hsa_employer");
    const interestIncome = payPerson === "Combined" ? others.reduce((s, o) => s + Number(o.amount || 0), 0) : 0;
    const fedRefund = refundApplies ? Number(m.fed_refund || 0) : 0;
    const stateRefund = refundApplies ? Number(m.state_refund || 0) : 0;
    const finalNet = netPay + fedRefund + stateRefund;
    const cls = v => (v >= 0 ? "pos" : "neg");
    const netTax = refundApplies ? (totalTax - fedRefund - stateRefund) : totalTax;

    document.getElementById("pay-kpi-strip").innerHTML = `
        <div class="stat-card"><div class="stat-label">Gross (${payPerson})</div><div class="stat-value">${fmt(gross)}</div></div>
        <div class="stat-card"><div class="stat-label">Paycheck Net</div><div class="stat-value">${fmt(netPay)}</div></div>
        <div class="stat-card"><div class="stat-label">Interest Income</div><div class="stat-value">${payPerson === "Combined" ? fmt(interestIncome) : "Joint"}</div></div>
        <div class="stat-card"><div class="stat-label">Final Net</div><div class="stat-value pos">${fmt(finalNet)}</div></div>
        <div class="stat-card"><div class="stat-label">Net Tax</div><div class="stat-value neg">${fmt(netTax)}</div><div class="stat-sub">${refundApplies ? `Withheld ${fmt(totalTax)}` : "Withheld (refund is joint)"}</div></div>
    `;
    document.getElementById("pay-kpi-strip-2").innerHTML = `
        <div class="stat-card"><div class="stat-label">Roth</div><div class="stat-value">${fmt(roth)}</div></div>
        <div class="stat-card"><div class="stat-label">401(k)</div><div class="stat-value">${fmt(k401)}</div></div>
        <div class="stat-card"><div class="stat-label">HSA</div><div class="stat-value">${fmt(hsa)}</div></div>
    `;

    document.getElementById("refunds-total-hint").textContent = refundApplies ? `Total: ${fmt(fedRefund + stateRefund)}` : "Joint";
    const editBtn = document.getElementById("btn-edit-refunds");
    editBtn.style.display = (refundApplies && !editingRefunds) ? "inline-block" : "none";
    const refundsBody = document.getElementById("pay-refunds-body");
    if (!refundApplies) {
        editingRefunds = false;
        refundsBody.innerHTML = `<div class="empty-hint">MFJ refunds are tracked under Combined.</div>`;
    } else if (!editingRefunds) {
        refundsBody.innerHTML = `<div class="refund-edit-grid">
            <div class="refund-edit-field"><label>Fed Refund</label><div class="refund-val ${cls(fedRefund)}">${fmt(fedRefund)}</div></div>
            <div class="refund-edit-field"><label>CA Refund</label><div class="refund-val ${cls(stateRefund)}">${fmt(stateRefund)}</div></div>
        </div>`;
    } else {
        refundsBody.innerHTML = `<div class="refund-edit-grid">
            <div class="refund-edit-field"><label for="inline-fed-refund">Fed Refund</label><input type="number" step="0.01" class="kpi-refund-input ${cls(fedRefund)}" id="inline-fed-refund" value="${fedRefund}"></div>
            <div class="refund-edit-field"><label for="inline-state-refund">CA Refund</label><input type="number" step="0.01" class="kpi-refund-input ${cls(stateRefund)}" id="inline-state-refund" value="${stateRefund}"></div>
        </div>
        <div class="refund-edit-actions">
            <button type="button" class="btn btn-secondary btn-sm" onclick="cancelRefundEdit()">Cancel</button>
            <button type="button" class="btn btn-primary btn-sm" onclick="saveInlineRefunds()">Save</button>
        </div>`;
    }

    document.getElementById("entries-year-label").textContent = activeYear;
    document.getElementById("entries-person-label").textContent = payPerson;
    document.getElementById("entries-count-hint").textContent = `${entries.length} entries`;

    const tbody = document.getElementById("entries-tbody");
    if (entries.length === 0) {
        tbody.innerHTML = `<tr><td colspan="10" class="empty-cell">No pay statements for ${activeYear} (${esc(payPerson)}).</td></tr>`;
    } else {
        tbody.innerHTML = entries.map(e => {
            const pretax = (e.pretax_401k || 0) + (e.hsa_employee || 0) + (e.pretax_other || 0);
            return `
                <tr>
                    <td>
                        <div class="entry-label">${esc(e.label)}${e.is_bonus ? ' <span class="badge-bonus">Bonus</span>' : ""}</div>
                        <div class="entry-sub">${esc(e.pay_date)}</div>
                    </td>
                    <td><span class="person-pill person-${(e.person || "Self").toLowerCase()}">${esc(e.person)}</span></td>
                    <td class="num">${fmt(e.gross)}</td>
                    <td class="num">${fmt(e.fed_tax)}</td>
                    <td class="num">${fmt(e.state_tax)}</td>
                    <td class="num">${fmt(e.total_tax)}</td>
                    <td class="num">${fmt(pretax)}</td>
                    <td class="num">${fmt(e.roth)}</td>
                    <td class="num pos">${fmt(e.net)}</td>
                    <td class="actions-cell">
                        <button class="btn btn-secondary btn-sm" onclick="openEditEntry(${e.id})">Edit</button>
                        <button class="btn btn-danger btn-sm" onclick="deleteEntry(${e.id})">&times;</button>
                    </td>
                </tr>
            `;
        }).join("");
    }

    const otherList = document.getElementById("other-list");
    if (others.length === 0) {
        otherList.innerHTML = `<div class="empty-hint">No 1099-INT / other income recorded for ${activeYear}.</div>`;
    } else {
        otherList.innerHTML = others.map(o => `
            <div class="other-item">
                <div>
                    <strong>${esc(o.source)}</strong>
                    <div class="entry-sub">${fmt(o.amount)}</div>
                </div>
                <button class="btn btn-danger btn-sm" onclick="deleteOther(${o.id})">&times;</button>
            </div>
        `).join("");
    }
}

function renderEstimatorTab() {
    if (!estDetail || !estDetail.tax_estimate) return;
    const m = estDetail.meta;
    const t = estDetail.tax_estimate;
    const tt = estDetail.tax_table;
    const others = estDetail.other_income || [];

    const badge = document.getElementById("tax-table-badge");
    if (tt && tt.is_custom) {
        badge.textContent = `Custom ${estimatorYear} Table`;
        badge.classList.add("custom");
    } else {
        badge.textContent = "Default 2026 Table";
        badge.classList.remove("custom");
    }

    document.getElementById("est-filing").value = m.filing_status || "MFJ";
    document.getElementById("est-state").value = m.state_code || "CA";
    document.getElementById("est-rem-self").value = m.remaining_paychecks_self || 0;
    document.getElementById("est-rem-spouse").value = m.remaining_paychecks_spouse || 0;

    const banner = document.getElementById("withholding-banner");
    const isOk = t.net_difference >= 0;
    banner.className = `withholding-banner ${isOk ? "banner-ok" : "banner-warn"}`;
    banner.innerHTML = isOk
        ? `<div><strong>${estimatorYear} On Track:</strong> Projected withholding covers estimated tax with a <strong>${fmt(t.net_difference)}</strong> refund buffer.</div>`
        : `<div><strong>${estimatorYear} Underwithheld Alert:</strong> Projected shortfall of <strong>${fmt(Math.abs(t.net_difference))}</strong>.` +
          (t.extra_per_paycheck > 0 ? ` Add <strong>${fmt(t.extra_per_paycheck)}</strong> extra withholding per remaining paycheck (${t.total_remaining_checks} left).` : "") +
          `</div>`;

    document.getElementById("est-kpi-strip").innerHTML = `
        <div class="stat-card"><div class="stat-label">Projected W-2 Gross</div><div class="stat-value">${fmt(t.proj_w2_gross)}</div></div>
        <div class="stat-card"><div class="stat-label">Projected AGI</div><div class="stat-value">${fmt(t.proj_agi)}</div></div>
        <div class="stat-card"><div class="stat-label">Est. Fed Tax vs WH</div><div class="stat-value ${t.fed_diff >= 0 ? "pos" : "neg"}">${fmt(t.total_fed_liability)} / ${fmt(t.proj_fed_withheld)}</div></div>
        <div class="stat-card"><div class="stat-label">Est. CA Tax vs WH</div><div class="stat-value ${t.state_diff >= 0 ? "pos" : "neg"}">${fmt(t.est_state_tax)} / ${fmt(t.proj_state_withheld)}</div></div>
        <div class="stat-card"><div class="stat-label">Projected Refund</div><div class="stat-value ${t.net_difference >= 0 ? "pos" : "neg"}">${fmt(t.net_difference)}</div></div>
    `;

    document.getElementById("est-breakdown-year").textContent = estimatorYear;
    document.getElementById("est-other-year").textContent = estimatorYear;
    document.getElementById("est-person-tbody").innerHTML = ["self", "spouse"].map(key => {
        const p = t[key];
        const label = key === "self" ? "Self" : "Spouse";
        return `
            <tr>
                <td><strong>${label}</strong></td>
                <td class="num">${p.regular_count} + ${p.bonus_count}</td>
                <td class="num">${fmt(p.ytd_gross)}</td>
                <td class="num">${fmt(p.proj_gross)}</td>
                <td class="num">${fmt(p.proj_fed)}</td>
                <td class="num">${fmt(p.proj_state)}</td>
            </tr>
        `;
    }).join("");

    const otherList = document.getElementById("est-other-list");
    if (others.length === 0) {
        otherList.innerHTML = `<div class="empty-hint">No 1099-INT / other income recorded for ${estimatorYear}. Add entries in Pay Details.</div>`;
    } else {
        otherList.innerHTML = others.map(o => `
            <div class="other-item">
                <div>
                    <strong>${esc(o.source)}</strong>
                    <div class="entry-sub">${fmt(o.amount)}</div>
                </div>
            </div>
        `).join("");
    }
}

async function selectYearFromHistory(yr) {
    activeYear = yr;
    editingRefunds = false;
    payPerson = historyPerson;
    document.getElementById("year-select").value = String(yr);
    document.querySelectorAll("#pay-person-tabs .subtab-btn").forEach(b => {
        b.classList.toggle("active", b.dataset.person === payPerson);
    });
    switchTab("pay");
    await loadYearDetail();
}

function switchTab(tab) {
    activeTab = tab;
    document.getElementById("tab-history").style.display = tab === "history" ? "flex" : "none";
    document.getElementById("tab-pay").style.display = tab === "pay" ? "flex" : "none";
    document.getElementById("tab-estimator").style.display = tab === "estimator" ? "flex" : "none";
    document.getElementById("tab-btn-history").classList.toggle("active", tab === "history");
    document.getElementById("tab-btn-pay").classList.toggle("active", tab === "pay");
    document.getElementById("tab-btn-estimator").classList.toggle("active", tab === "estimator");
    if (tab === "history") renderHistoryTab();
    if (tab === "pay") loadYearDetail();
    if (tab === "estimator") loadEstimatorDetail();
}

function showModal(id) { document.getElementById(id).style.display = "flex"; }
function hideModal(id) { document.getElementById(id).style.display = "none"; }

function cancelRefundEdit() {
    editingRefunds = false;
    renderPayTab();
}

async function saveInlineRefunds() {
    const fed = parseFloat(document.getElementById("inline-fed-refund")?.value || "0");
    const st = parseFloat(document.getElementById("inline-state-refund")?.value || "0");
    await fetch(`/api/year/${activeYear}/meta`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fed_refund: fed, state_refund: st }),
    });
    editingRefunds = false;
    await loadYears();
    await loadYearDetail();
}

function openAddEntry() {
    document.getElementById("entry-modal-title").textContent = "Add Pay Stub";
    document.getElementById("entry-form").reset();
    document.getElementById("entry-id").value = "";
    document.getElementById("entry-year").value = activeTab === "estimator" ? estimatorYear : activeYear;
    document.getElementById("entry-person").value = payPerson === "Spouse" ? "Spouse" : "Self";
    showModal("entry-modal");
}

function openEditEntry(id) {
    const e = (yearDetail?.entries || []).find(x => x.id === id);
    if (!e) return;
    document.getElementById("entry-modal-title").textContent = "Edit Pay Stub";
    document.getElementById("entry-id").value = e.id;
    document.getElementById("entry-year").value = e.tax_year;
    document.getElementById("entry-person").value = e.person || "Self";
    document.getElementById("entry-date").value = e.pay_date || "";
    document.getElementById("entry-label").value = e.label || "";
    document.getElementById("entry-bonus").checked = Boolean(e.is_bonus);
    document.getElementById("entry-gross").value = e.gross || 0;
    document.getElementById("entry-net").value = e.net || 0;
    document.getElementById("entry-fed").value = e.fed_tax || 0;
    document.getElementById("entry-state").value = e.state_tax || 0;
    document.getElementById("entry-fica").value = e.fica_tax || 0;
    document.getElementById("entry-401k").value = e.pretax_401k || 0;
    document.getElementById("entry-hsa-emp").value = e.hsa_employee || 0;
    document.getElementById("entry-pretax-other").value = e.pretax_other || 0;
    document.getElementById("entry-roth").value = e.roth || 0;
    document.getElementById("entry-hsa-work").value = e.hsa_employer || 0;
    document.getElementById("entry-notes").value = e.notes || "";
    showModal("entry-modal");
}

async function deleteEntry(id) {
    if (!confirm("Delete this pay stub?")) return;
    await fetch(`/api/entries/${id}`, { method: "DELETE" });
    await loadYears();
    await loadYearDetail();
}

async function deleteOther(id) {
    await fetch(`/api/other-income/${id}`, { method: "DELETE" });
    await loadYears();
    await loadYearDetail();
}

/* Tax Table Editor */
function syncTaxTableInputsFromDOM() {
    if (!editingTaxTable) return;
    editingTaxTable.fed_std_deduction[ttFiling] = parseFloat(document.getElementById("tt-fed-std").value || "0");
    editingTaxTable.ca_std_deduction[ttFiling] = parseFloat(document.getElementById("tt-ca-std").value || "0");
    editingTaxTable.addl_medicare_threshold[ttFiling] = parseFloat(document.getElementById("tt-addl-med").value || "0");

    const readRows = tbodyId => Array.from(document.querySelectorAll(`#${tbodyId} tr`)).map(tr => {
        const capRaw = tr.querySelector(".tt-cap").value.trim();
        const rateRaw = tr.querySelector(".tt-rate").value.trim();
        return {
            cap: capRaw === "" ? null : parseFloat(capRaw),
            rate: parseFloat(rateRaw || "0"),
        };
    });
    editingTaxTable.fed_brackets[ttFiling] = readRows("tt-fed-tbody");
    editingTaxTable.ca_brackets[ttFiling] = readRows("tt-ca-tbody");
}

function renderBracketRows(tbodyId, rows, type) {
    document.getElementById(tbodyId).innerHTML = rows.map((r, idx) => `
        <tr>
            <td><input type="number" class="bracket-input tt-cap" step="1" value="${r.cap === null || r.cap === undefined ? "" : r.cap}" placeholder="Top (∞)"></td>
            <td><input type="number" class="bracket-input tt-rate" step="0.1" value="${r.rate}"></td>
            <td><button type="button" class="btn btn-danger btn-sm" onclick="removeBracketRow('${type}', ${idx})">&times;</button></td>
        </tr>
    `).join("");
}

function renderTaxTableEditor() {
    if (!editingTaxTable) return;
    document.getElementById("tt-modal-year").textContent = estimatorYear;
    document.querySelectorAll("#tt-filing-tabs .subtab-btn").forEach(b => {
        b.classList.toggle("active", b.dataset.filing === ttFiling);
    });
    document.getElementById("tt-fed-std").value = editingTaxTable.fed_std_deduction[ttFiling];
    document.getElementById("tt-ca-std").value = editingTaxTable.ca_std_deduction[ttFiling];
    document.getElementById("tt-addl-med").value = editingTaxTable.addl_medicare_threshold[ttFiling];
    renderBracketRows("tt-fed-tbody", editingTaxTable.fed_brackets[ttFiling], "fed");
    renderBracketRows("tt-ca-tbody", editingTaxTable.ca_brackets[ttFiling], "ca");
}

function removeBracketRow(type, idx) {
    syncTaxTableInputsFromDOM();
    const key = type === "fed" ? "fed_brackets" : "ca_brackets";
    if (editingTaxTable[key][ttFiling].length <= 1) return;
    editingTaxTable[key][ttFiling].splice(idx, 1);
    renderTaxTableEditor();
}

async function openTaxTableModal() {
    const res = await fetch(`/api/tax-tables/${estimatorYear}`);
    const data = await res.json();
    editingTaxTable = JSON.parse(JSON.stringify(data.config));
    ttFiling = document.getElementById("est-filing").value || "MFJ";
    renderTaxTableEditor();
    showModal("tax-table-modal");
}

document.addEventListener("DOMContentLoaded", async () => {
    await loadYears();
    await loadYearDetail();

    document.getElementById("tab-btn-history").addEventListener("click", () => switchTab("history"));
    document.getElementById("tab-btn-pay").addEventListener("click", () => switchTab("pay"));
    document.getElementById("tab-btn-estimator").addEventListener("click", () => switchTab("estimator"));

    document.querySelectorAll("#history-person-tabs .subtab-btn").forEach(btn => {
        btn.addEventListener("click", async () => {
            historyPerson = btn.dataset.person;
            document.querySelectorAll("#history-person-tabs .subtab-btn").forEach(b => b.classList.toggle("active", b === btn));
            await loadYears();
        });
    });

    document.querySelectorAll("#pay-person-tabs .subtab-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            payPerson = btn.dataset.person;
            editingRefunds = false;
            document.querySelectorAll("#pay-person-tabs .subtab-btn").forEach(b => b.classList.toggle("active", b === btn));
            renderPayTab();
        });
    });

    document.getElementById("year-select").addEventListener("change", async e => {
        activeYear = parseInt(e.target.value, 10);
        editingRefunds = false;
        await loadYearDetail();
    });

    document.getElementById("est-year-select").addEventListener("change", async e => {
        estimatorYear = parseInt(e.target.value, 10);
        await loadEstimatorDetail();
    });

    document.getElementById("btn-save-est-meta").addEventListener("click", async () => {
        await fetch(`/api/year/${estimatorYear}/meta`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                filing_status: document.getElementById("est-filing").value,
                state_code: document.getElementById("est-state").value,
                remaining_paychecks_self: parseInt(document.getElementById("est-rem-self").value || "0", 10),
                remaining_paychecks_spouse: parseInt(document.getElementById("est-rem-spouse").value || "0", 10),
            }),
        });
        await loadEstimatorDetail();
    });

    document.getElementById("btn-edit-tax-tables").addEventListener("click", openTaxTableModal);
    document.querySelectorAll("#tt-filing-tabs .subtab-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            syncTaxTableInputsFromDOM();
            ttFiling = btn.dataset.filing;
            renderTaxTableEditor();
        });
    });
    document.getElementById("btn-add-fed-bracket").addEventListener("click", () => {
        syncTaxTableInputsFromDOM();
        editingTaxTable.fed_brackets[ttFiling].push({ cap: null, rate: 37.0 });
        renderTaxTableEditor();
    });
    document.getElementById("btn-add-ca-bracket").addEventListener("click", () => {
        syncTaxTableInputsFromDOM();
        editingTaxTable.ca_brackets[ttFiling].push({ cap: null, rate: 12.3 });
        renderTaxTableEditor();
    });
    document.getElementById("btn-save-tax-table").addEventListener("click", async () => {
        syncTaxTableInputsFromDOM();
        await fetch(`/api/tax-tables/${estimatorYear}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(editingTaxTable),
        });
        hideModal("tax-table-modal");
        await loadEstimatorDetail();
    });
    document.getElementById("btn-reset-tax-table").addEventListener("click", async () => {
        if (!confirm(`Reset ${estimatorYear} tax tables to default?`)) return;
        const res = await fetch(`/api/tax-tables/${estimatorYear}`, { method: "DELETE" });
        const data = await res.json();
        editingTaxTable = JSON.parse(JSON.stringify(data.config));
        renderTaxTableEditor();
        await loadEstimatorDetail();
    });

    document.getElementById("btn-edit-refunds").addEventListener("click", () => { editingRefunds = true; renderPayTab(); });
    document.getElementById("btn-add-entry").addEventListener("click", openAddEntry);
    document.getElementById("entry-form").addEventListener("submit", async e => {
        e.preventDefault();
        const id = document.getElementById("entry-id").value;
        const payload = {
            tax_year: parseInt(document.getElementById("entry-year").value, 10),
            person: document.getElementById("entry-person").value,
            pay_date: document.getElementById("entry-date").value,
            label: document.getElementById("entry-label").value.trim(),
            is_bonus: document.getElementById("entry-bonus").checked ? 1 : 0,
            gross: parseFloat(document.getElementById("entry-gross").value || "0"),
            net: parseFloat(document.getElementById("entry-net").value || "0"),
            fed_tax: parseFloat(document.getElementById("entry-fed").value || "0"),
            state_tax: parseFloat(document.getElementById("entry-state").value || "0"),
            fica_tax: parseFloat(document.getElementById("entry-fica").value || "0"),
            pretax_401k: parseFloat(document.getElementById("entry-401k").value || "0"),
            hsa_employee: parseFloat(document.getElementById("entry-hsa-emp").value || "0"),
            pretax_other: parseFloat(document.getElementById("entry-pretax-other").value || "0"),
            roth: parseFloat(document.getElementById("entry-roth").value || "0"),
            hsa_employer: parseFloat(document.getElementById("entry-hsa-work").value || "0"),
            notes: document.getElementById("entry-notes").value.trim(),
        };
        await fetch(id ? `/api/entries/${id}` : "/api/entries", {
            method: id ? "PUT" : "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
        activeYear = payload.tax_year;
        hideModal("entry-modal");
        await loadYears();
        await loadYearDetail();
        if (activeTab === "estimator") await loadEstimatorDetail();
    });

    document.getElementById("other-form").addEventListener("submit", async e => {
        e.preventDefault();
        await fetch("/api/other-income", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                tax_year: activeYear,
                source: document.getElementById("other-source").value.trim(),
                amount: parseFloat(document.getElementById("other-amount").value || "0"),
                fed_tax_withheld: 0,
            }),
        });
        document.getElementById("other-form").reset();
        await loadYears();
        await loadYearDetail();
    });

    document.querySelectorAll("[data-close]").forEach(btn => {
        btn.addEventListener("click", () => hideModal(btn.dataset.close));
    });
    document.querySelectorAll(".modal-overlay").forEach(ov => {
        ov.addEventListener("click", e => { if (e.target === ov) hideModal(ov.id); });
    });
});
