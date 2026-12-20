import { expect, test } from '@odoo/hoot';
import { mountWithCleanup } from '@web/../tests/web_test_helpers';
import { MebCuttingPlan } from '@meb/cutting_plan';
import { defineMailModels } from '@mail/../tests/mail_test_helpers';
import { click } from '@odoo/hoot-dom';
import { animationFrame } from '@odoo/hoot-mock';

defineMailModels();
const image = 'data:image/svg+xml;base64,' + btoa('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><rect width="100" height="100"/></svg>');
const board = { diagram: image, sections: [{ side: 'TOP', segments: [{ label: '#1.1', length_mm: 1016 }] }], pieces: [{}], leftovers: [] };

test('sheet summary and native tabs select full sheets across sheet types', async () => {
    await mountWithCleanup(MebCuttingPlan, { noMainContainer: true, props: { name: 'cutting_plan', record: { data: { cutting_plan: [
        { product_id: 1, name: 'Customer Sheet', length_mm: 2032, width_mm: 1016,
            sheet_count: 2, piece_count: 2, kerf_mm: 5, unplaced: [], sheets: [board, board] },
        { product_id: 2, name: 'ABC Sheet', length_mm: 2440, width_mm: 1220,
            sheet_count: 1, piece_count: 1, kerf_mm: 5, unplaced: [], sheets: [board] },
    ] } } } });
    expect('.meb_sheet_requirements tbody tr').toHaveCount(2);
    expect('.meb_sheet_requirements tbody tr:first-child').toHaveText(/Customer Sheet.*2032 mm x 1016 mm.*2.*2/);
    expect('.meb_sheet_tabs .nav-link').toHaveCount(3);
    expect('.meb_sheet_diagram').toHaveCount(1);
    expect('.meb_piece_diagram').toHaveCount(0);
    expect('.o_meb_cutting_plan').toHaveText(/Saw cut: 5 mm/);
    expect('.meb_sheet_diagram').toHaveAttribute('alt', 'Sheet 1: 2032 mm x 1016 mm');
    await click('.meb_sheet_tabs .nav-link[name="sheet_1_1"]');
    await animationFrame();
    expect('.meb_sheet_diagram').toHaveAttribute('alt', 'Sheet 2: 2032 mm x 1016 mm');
    await click('.meb_sheet_tabs .nav-link[name="sheet_2_0"]');
    await animationFrame();
    expect('.meb_sheet_diagram').toHaveAttribute('alt', 'Sheet 1: 2440 mm x 1220 mm');
    expect('.meb_sheet_diagram').toHaveCount(1);
});

test('cutting layout keeps missing dimensions and unplaced-piece warnings', async () => {
    await mountWithCleanup(MebCuttingPlan, { noMainContainer: true, props: { name: 'cutting_plan', record: { data: { cutting_plan: [
        { product_id: 1, name: 'Unconfigured Sheet', length_mm: 0, width_mm: 0, missing_dimensions: true },
        { product_id: 2, name: 'Small Sheet', length_mm: 100, width_mm: 100,
            sheet_count: 0, piece_count: 3, unplaced: [{ label: 'Door', qty: 3 }], sheets: [] },
        { product_id: 3, name: 'Large job', length_mm: 100, width_mm: 100, too_large: true },
    ] } } } });
    expect('.o_meb_cutting_plan .alert-warning').toHaveCount(2);
    expect('.o_meb_cutting_plan .alert-danger').toHaveText(/Door.*x3/);
    expect('.meb_sheet_diagram').toHaveCount(0);
});
