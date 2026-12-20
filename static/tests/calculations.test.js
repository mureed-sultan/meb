import { expect, test } from '@odoo/hoot';
import { toMm, fromMm, calculate, totals, parseLength, sheetEstimate } from '@meb/calculations';
import { MebBookingGrid } from '@meb/cutting_grid';
import { mountWithCleanup } from '@web/../tests/web_test_helpers';
import { click, edit, press } from '@odoo/hoot-dom';
import { animationFrame } from '@odoo/hoot-mock';
import { defineMailModels } from '@mail/../tests/mail_test_helpers';

defineMailModels();

const fixture = [[79.87,19.87,6,1196.88,99.74],[31.12,19.87,6,611.88,50.99],[31.12,18.87,3,299.94,25],[23.62,8.87,3,194.94,16.25]];
test('legacy HALF-UP fixture and rounded header totals', () => {
    const rows = fixture.map(([l,w,qty,inches,feet]) => {
        const row = { length_mm: toMm(l), width_mm: toMm(w), qty, edge_l1:true,edge_l2:true,edge_w1:true,edge_w2:true };
        expect(calculate(row)).toEqual({ inches, feet });
        return row;
    });
    expect(totals(rows)).toEqual({ panels:18,inches:2303.64,feet:191.98 });
});
test('round trips and fractions', () => {
    for (const n of [79.87,.5,120]) { expect(fromMm(toMm(n))).toBe(n); }
    expect(parseLength('79 7/8')).toBe(79.875);
    expect(parseLength('79-7/8')).toBe(79.875);
    expect(toMm(101.6, 'cm')).toBe(1016);
    expect(fromMm(1016, 'cm')).toBe(101.6);
});

test('live sheet count matches the cutting layout, saw width and sheet configuration', () => {
    const sheets = [{ id: 1, name: '40x20', length: 2032, width: 1016, allowRotation: true }];
    const rows = [{ length_mm: 1016, width_mm: 508, qty: 4, sheet_product_id: 1 }];
    expect(sheetEstimate(rows, sheets, 3)).toEqual({ panels: 4, sheets: 2, byType: [{ id: 1, name: '40x20', pieces: 4, sheets: 2, unplaced: 0 }] });
    expect(sheetEstimate(rows, [{ id: 1, name: '40x20' }], 3).sheets).toBe(null);
});

test('sheet type text suggests existing sheets and accepts custom names', async () => {
    const api = {};
    await mountWithCleanup(MebBookingGrid, { noMainContainer: true, props: { options: {
        sheets: [{ id: 1, name: 'Test Sheet', length: 2438.4, width: 1219.2, allowRotation: true }],
        sheetDefaults: { length: 2438.4, width: 1219.2, allowRotation: true },
        allowance: 0, maxPanel: 5000, maxLines: 200,
    }, api, onChange: () => {} } });
    expect('.meb_sheet').toHaveAttribute('type', 'text');
    expect('#meb_sheet_types option').toHaveAttribute('value', 'Test Sheet');
    await click('.meb_entry .meb_length'); await edit('40');
    await click('.meb_entry .meb_width'); await edit('20');
    await click('.meb_entry .meb_sheet'); await edit('  test sheet  ');
    await click('.meb_add'); await animationFrame();
    expect(api.serialize()[0].sheet_product_id).toBe(1);
    await click('.meb_saved .meb_sheet'); await edit('Custom Oak');
    await animationFrame();
    expect(api.serialize()[0].sheet_product_id).toBe(0);
    expect(api.serialize()[0].sheet_name).toBe('Custom Oak');
    expect('.meb_total_sheets').toHaveText('1');
    expect('.meb_sheet_estimate_type').toHaveText(/Custom Oak: 1 sheets/);
    api.validate();
    await click('.meb_saved .meb_sheet'); await edit('   ');
    await animationFrame();
    expect(() => api.validate()).toThrow(/Enter a sheet type/);
});

test('custom sheet estimates group matching names and keep different names separate', () => {
    const row = { length_mm: 1016, width_mm: 508, qty: 1, sheet_product_id: 0 };
    const result = sheetEstimate([
        { ...row, sheet_name: 'Oak' }, { ...row, sheet_name: ' OAK ' }, { ...row, sheet_name: 'Pine' },
    ], [], 5, { length: 2438.4, width: 1219.2, allowRotation: true });
    expect(result.sheets).toBe(2);
    expect(result.byType.map(item => [item.name, item.pieces])).toEqual([['Oak', 2], ['Pine', 1]]);
});

test('a custom sheet can be added without configured suggestions and carries to the next row', async () => {
    const api = {};
    await mountWithCleanup(MebBookingGrid, { noMainContainer: true, props: { options: {
        sheets: [], allowance: 0, maxPanel: 5000, maxLines: 200,
    }, api, onChange: () => {} } });
    await click('.meb_entry .meb_length'); await edit('40');
    await click('.meb_entry .meb_width'); await edit('20');
    await click('.meb_entry .meb_sheet'); await edit('Custom Oak');
    await click('.meb_add'); await animationFrame();
    expect('.meb_saved').toHaveCount(1);
    expect('.meb_entry .meb_sheet').toHaveValue('Custom Oak');
    expect(api.serialize()[0].sheet_name).toBe('Custom Oak');
    expect(api.serialize()[0].sheet_product_id).toBe(0);
});

test('centimetre entry shows millimetres and preserves sizes when switching units', async () => {
    const api = {};
    await mountWithCleanup(MebBookingGrid, { noMainContainer: true, props: { options: { sheets: [{ id: 1, name: 'Sheet' }], allowance: 0, maxPanel: 5000, maxLines: 200 }, api, onChange: () => {} } });
    api.setUnit('cm');
    await animationFrame();
    await click('.meb_entry .meb_length'); await edit('101.6');
    await click('.meb_entry .meb_width'); await edit('50.8');
    await animationFrame();
    expect('.meb_entry .meb_length_mm').toHaveText('1016 mm');
    expect('.meb_entry .meb_width_mm').toHaveText('508 mm');
    await click('.meb_add'); await animationFrame();
    expect(api.serialize()[0].length).toBe(101.6);
    await click('.meb_entry .meb_length'); await edit('20 1/2');
    api.setUnit('mm'); await animationFrame();
    expect('.meb_saved .meb_length').toHaveValue('101.6');
    expect('.meb_entry .meb_length').toHaveValue('20 1/2');
    api.setUnit('inch'); await animationFrame();
    expect('.meb_saved .meb_length').toHaveValue('101.6');
    api.setUnit('cm'); await animationFrame();
    expect('.meb_saved .meb_length').toHaveValue('101.6');
    expect('.meb_entry .meb_length').toHaveValue('20 1/2');
    await click('.meb_saved .meb_width'); await edit('25.4');
    await animationFrame();
    expect('.meb_saved .meb_width_mm').toHaveText('254 mm');
    expect(api.serialize()[0].width).toBe(25.4);
});
test('Owl grid entry, units, inline edits and bulk deletion', async () => {
    const api = {};
    await mountWithCleanup(MebBookingGrid, { noMainContainer: true, props: { options: { sheets:[{id:1,name:'Test Sheet'}], allowance:0, maxPanel:5000, maxLines:200 }, api, onChange:()=>{} } });
    await click('.meb_entry .meb_length'); await edit('79.87');
    await click('.meb_entry .meb_width'); await edit('19.87');
    await click('.meb_entry .meb_qty'); await edit('6');
    await click('.meb_add'); await animationFrame();
    expect('.meb_saved').toHaveCount(1);
    expect('.meb_total_feet').toHaveText('99.74');
    api.setUnit('mm'); await animationFrame();
    expect(api.serialize()[0].length).toBe(79.87);
    api.setUnit('inch'); await animationFrame();
    expect(toMm(api.serialize()[0].length)).toBe(2028.698);
    await click('.meb_saved .meb_qty'); await edit('3'); await animationFrame();
    expect('.meb_total_panels').toHaveText('3');
    await click('.meb_saved .meb_select');
    await click('.meb_bulk > button'); await animationFrame();
    await click('.meb_bulk .btn-danger'); await animationFrame();
    expect('.meb_saved').toHaveCount(0);
});

test('keyboard adds a cutting row and returns focus to length', async () => {
    const api = {};
    await mountWithCleanup(MebBookingGrid, { noMainContainer: true, props: { options: { sheets: [{ id: 1, name: 'Sheet' }], allowance: 0, maxPanel: 5000, maxLines: 200 }, api, onChange: () => {} } });
    api.focusEntry();
    await edit('40');
    await press('Enter');
    await edit('20');
    await press('Tab');
    await press(' ');
    await click('.meb_entry .meb_qty');
    await edit('2');
    await press('Enter');
    await animationFrame();
    expect('.meb_saved').toHaveCount(1);
    expect('.meb_entry .meb_length').toBeFocused();
    expect(api.serialize()[0].edge_l1).toBe(false);
    expect(api.serialize()[0].qty).toBe(2);
});
