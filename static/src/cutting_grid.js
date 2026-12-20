import { Component, proxy, signal, t, useProps } from '@odoo/owl';
import { _t } from '@web/core/l10n/translation';
import { calculate, toMm, parseLength, sheetEstimate, totals } from './calculations';

export class MebBookingGrid extends Component {
    static template = 'meb.BookingGrid';
    props = useProps({ options: t.object(), onChange: t.function(), api: t.object() });
    lengthRef = signal.ref();
    setup() {
        this.nextId = 1;
        this.state = proxy({ unit: 'inch', rows: [], entry: this.newRow(), error: '', confirmDelete: false, notice: '',
            sheetSummary: { panels: 0, sheets: 0, byType: [] } });
        this.props.api.setUnit = (unit) => this.setUnit(unit);
        this.props.api.serialize = () => this.serialize();
        this.props.api.validate = () => this.validateAll();
        this.props.api.focusEntry = () => this.lengthRef()?.focus();
        this.props.api.markError = n => this.state.rows.forEach((row, i) => { row.invalid = i === n - 1; });
    }
    newRow(sheet = this.props.options.sheets[0]?.id || 0, name = '') {
        return { id: this.nextId++, length: '', width: '', length_mm: 0, width_mm: 0, qty: 1,
            edge_l1: true, edge_l2: true, edge_w1: true, edge_w2: true,
            sheet_product_id: sheet, sheet_name: name || this.props.options.sheets.find(s => s.id === sheet)?.name || '',
            selected: false, panel_name: '' };
    }
    get summary() { return totals(this.state.rows, this.props.options.allowance); }
    get sheetSummary() { return this.state.sheetSummary; }
    preview(row) { return calculate(row, this.props.options.allowance); }
    number(value) { return Number.isFinite(value) ? value.toFixed(2) : '0.00'; }
    dimension(row, field, event) {
        row[field] = event.target.value;
        try { row[`${field}_mm`] = toMm(row[field], this.state.unit); }
        catch { row[`${field}_mm`] = 0; }
        this.notify();
    }
    update(row, field, event) {
        row[field] = event.target.type === 'checkbox' ? event.target.checked : Number(event.target.value);
        this.notify(['qty', 'sheet_product_id'].includes(field));
    }
    sheet(row, event) {
        row.sheet_name = event.target.value;
        row.sheet_product_id = this.props.options.sheets.find(s => s.name.trim().toLowerCase() === row.sheet_name.trim().toLowerCase())?.id || 0;
        this.notify();
    }
    validate(row) {
        if (!(row.length_mm > 0 && row.width_mm > 0) || row.length_mm > this.props.options.maxPanel || row.width_mm > this.props.options.maxPanel) {
            throw new Error(_t('Enter positive dimensions within the workshop size limit.'));
        }
        if (!Number.isInteger(row.qty) || row.qty < 1 || row.qty > 9999) { throw new Error(_t('Quantity must be a whole number from 1 to 9999.')); }
        if (!row.sheet_name.trim() || row.sheet_name.length > 150) { throw new Error(_t('Enter a sheet type of up to 150 characters.')); }
    }
    validateAll() {
        if (!this.state.rows.length) { throw new Error(_t('Add at least one cutting row.')); }
        this.state.rows.forEach((row, i) => {
            try { this.validate(row); } catch (e) { throw new Error(`${_t('Row')} ${i + 1}: ${e.message}`); }
        });
        if (this.state.entry.length || this.state.entry.width) { throw new Error(_t('Add or clear the unfinished entry row before submitting.')); }
    }
    add() {
        try {
            this.validate(this.state.entry);
            if (this.state.rows.length >= this.props.options.maxLines) { throw new Error(_t('Maximum row count reached.')); }
            const row = { ...this.state.entry };
            this.state.rows.push(row);
            this.state.entry = this.newRow(row.sheet_product_id, row.sheet_name);
            this.state.error = '';
            this.notify();
            this.lengthRef()?.focus();
        } catch (error) { this.state.error = error.message; }
    }
    onKey(event) {
        if (event.ctrlKey || event.altKey || event.metaKey || event.isComposing) { return; }
        const entry = event.target.closest('.meb_entry');
        if (event.key === 'Enter' && entry && !event.target.matches('.meb_sheet')) {
            event.preventDefault();
            if (event.target.matches('.meb_qty, .meb_add')) { this.add(); }
            else {
                const fields = [...entry.querySelectorAll('input, select, button')];
                fields[fields.indexOf(event.target) + 1]?.focus();
            }
        }
    }
    remove(row) { this.state.rows = this.state.rows.filter(r => r.id !== row.id); this.notify(); }
    deleteSelected() {
        this.state.rows = this.state.rows.filter(r => !r.selected);
        this.state.confirmDelete = false;
        this.notify();
    }
    setUnit(unit) {
        if (!['inch', 'cm', 'mm'].includes(unit) || unit === this.state.unit) { return; }
        this.state.unit = unit;
        for (const row of [...this.state.rows, this.state.entry]) {
            for (const field of ['length', 'width']) {
                try { row[`${field}_mm`] = toMm(row[field], unit); }
                catch { row[`${field}_mm`] = 0; }
            }
        }
        this.state.notice = _t('Unit changed. Entered numbers stay the same; totals use the selected unit.');
        this.notify();
    }
    serialize() {
        return this.state.rows.map(row => ({ panel_name: row.panel_name, length: parseLength(row.length), width: parseLength(row.width),
            qty: row.qty, edge_l1: row.edge_l1, edge_l2: row.edge_l2, edge_w1: row.edge_w1, edge_w2: row.edge_w2,
            sheet_product_id: row.sheet_product_id, sheet_name: row.sheet_name.trim() }));
    }
    notify(recalculateSheets = true) {
        if (recalculateSheets) {
            this.state.sheetSummary = sheetEstimate([...this.state.rows, this.state.entry],
                this.props.options.sheets, this.props.options.kerfMm, this.props.options.sheetDefaults);
        }
        this.props.onChange(this.state.rows.length);
    }
}
