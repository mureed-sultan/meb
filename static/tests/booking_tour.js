import { registry } from '@web/core/registry';
function checkPortalLayout() {
    const root = document.querySelector('#wrap');
    if (root.scrollWidth > root.clientWidth + 1) throw new Error(`Portal overflows: ${root.scrollWidth} > ${root.clientWidth}`);
    if (window.innerWidth < 992) {
        const table = root.querySelector('.meb_grid .table-responsive');
        if (table && table.scrollWidth > table.clientWidth + 1) throw new Error('Cutting rows need horizontal scrolling on mobile');
        for (const row of root.querySelectorAll('.meb_cutting_table tbody tr')) {
            const rect = label => row.querySelector(`[data-label="${label}"]`).getBoundingClientRect();
            if (Math.abs(rect('Length').top - rect('Width').top) > 1) throw new Error('Length and width must be side by side');
            const edges = ['Length E1', 'Length E2', 'Width E1', 'Width E2'].map(label => rect(label).top);
            if (Math.max(...edges) - Math.min(...edges) > 1) throw new Error('All four edge choices must share a row');
        }
    }
}
registry.category('web_tour.tours').add('meb_mobile_cutting_layout', {
    steps: () => [{ trigger: '.meb_entry .meb_sheet', run() {
        checkPortalLayout();
        document.querySelector('.meb_entry').scrollIntoView({ block: 'center' });
    } }],
});
registry.category('web_tour.tours').add('meb_carpenter_responsive', {
    steps: () => [
        { trigger: '#meb_carpenter_login', run() {
            checkPortalLayout();
            if (window.innerWidth < 768 && this.anchor.getBoundingClientRect().top > window.innerHeight - 100) throw new Error('Login fields are below the mobile screen');
        } },
        { trigger: '#meb_carpenter_login', run: 'edit responsive_carpenter' },
        { trigger: '#meb_carpenter_password', run: 'edit wrong-password' },
        { trigger: '.meb_login_card button[type="submit"]', run: 'click', expectUnloadPage: true },
        { trigger: '.meb_login_card .alert-danger', run: checkPortalLayout },
        { trigger: '#meb_carpenter_password', run: 'edit responsive_carpenter' },
        { trigger: '.meb_login_card button[type="submit"]', run: 'click', expectUnloadPage: true },
        { trigger: '#meb_order_status', run() {
            this.anchor.value = 'all';
            this.anchor.dispatchEvent(new Event('change', { bubbles: true }));
        } },
        { trigger: '.meb_order_card', run: checkPortalLayout },
        { trigger: '#meb_order_search', run: 'edit NoSuchCustomer' },
        { trigger: '.meb_no_matches:not([hidden])' },
        { trigger: '#meb_order_search', run: 'edit ' },
        { trigger: '.meb_order_card:not([hidden])', run: checkPortalLayout },
        { trigger: '.meb_orders_intro a[href="/meb/carpenter/booking"]', run: 'click', expectUnloadPage: true },
        { trigger: '.meb_entry .meb_sheet', run: checkPortalLayout },
        ...registry.category('web_tour.tours').get('meb_carpenter_sheet_text').steps(),
    ],
});
registry.category('web_tour.tours').add('meb_carpenter_sheet_text', {
    steps: () => [
        { trigger: '.o_meb_booking_form', run() {
            if (this.anchor.getAttribute('action') !== `${window.location.pathname}/submit`) throw new Error('Use the matching booking submission endpoint');
            const phone = this.anchor.querySelector('[name="customer_phone"]');
            if (window.location.pathname.includes('/carpenter/')) {
                if (phone) throw new Error('Carpenter bookings must not request a customer phone');
                if (this.anchor.querySelector('label[for="meb_name"]').textContent.trim() !== 'Customer / Project Name') throw new Error('Use the customer/project reference label');
            } else {
                phone.value = '123';
                phone.dispatchEvent(new Event('input', { bubbles: true }));
            }
        } },
        { trigger: '#meb_name', run: 'edit Sheet Text Customer' },
        { trigger: '#meb_address', run: 'edit Mardan Workshop' },
        { trigger: '#meb_type', run() {
            this.anchor.value = [...this.anchor.options].find(option => option.value).value;
            this.anchor.dispatchEvent(new Event('change', { bubbles: true }));
        } },
        { trigger: '.meb_entry .meb_length', run() { checkPortalLayout(); } },
        { trigger: '.meb_entry .meb_length', run: 'edit 40' },
        { trigger: '.meb_entry .meb_width', run: 'edit 20' },
        { trigger: '.meb_entry input.meb_sheet[list="meb_sheet_types"]', run: 'edit Carpenter Custom Sheet' },
        { trigger: '.meb_entry .meb_sheet', run() {
            if (!document.querySelector('#meb_sheet_types option')) throw new Error('Existing sheet suggestions must remain available');
        } },
        { trigger: '.meb_add', run: 'click' },
        { trigger: '.meb_saved .meb_sheet:value(Carpenter Custom Sheet)', run: checkPortalLayout },
        { trigger: '.meb_submit', run: 'click' },
        { trigger: '.meb_success:not([hidden]) .meb_booking_number', run: checkPortalLayout },
    ],
});
registry.category('web_tour.tours').add('meb_manual_services', {
    steps: () => [
        { trigger: '.o_field_widget[name="sheet_service_qty"] input', run() {
            if (Number(this.anchor.value.replaceAll(',', '')) !== 1) throw new Error('Sheets Processed must start with the sketch sheet count');
        } },
        { trigger: '.o_field_widget[name="sheet_service_qty"] input', run: 'edit 3' },
        { trigger: '.o_meb_booking button[name="action_use_sketch_sheet_count"]', run: 'click' },
        { trigger: '.o_field_widget[name="sheet_service_qty"] input:value(1), .o_field_widget[name="sheet_service_qty"] input:value(1.00)', run() {
            if (Number(this.anchor.value.replaceAll(',', '')) !== 1) throw new Error('Use Sketch Count must restore the calculated count');
        } },
        { trigger: '.o_field_widget[name="sheet_service_qty"] input', run: 'edit 3' },
        { trigger: '.o_field_widget[name="sheet_service_rate"] input', run: 'edit 125' },
        { trigger: '.o_field_widget[name="charge_line_ids"] .o_field_x2many_list_row_add button', run: 'click' },
        { trigger: '.o_field_widget[name="charge_line_ids"] .o_data_cell[name="name"] input', run: 'edit Sheet from market' },
        { trigger: '.o_field_widget[name="charge_line_ids"] .o_data_cell[name="qty"] input', run: 'edit 2' },
        { trigger: '.o_field_widget[name="charge_line_ids"] .o_data_cell[name="rate"] input', run: 'edit 400' },
        { trigger: '.o_field_widget[name="job_detail"] input', run: 'click' },
        { trigger: '.o_field_widget[name="sheet_amount"]:contains(375)' },
        { trigger: '.o_field_widget[name="charges_amount"]:contains(800)', run() {
            if (document.documentElement.scrollWidth > window.innerWidth + 1) throw new Error('Extra charge entries must fit the screen');
        } },
        { trigger: '.o_field_widget[name="amount_net"]:contains(1,175)' },
        { trigger: '.o_meb_booking button[name="action_confirm"]', run: 'click' },
        { trigger: '.o_meb_booking:not(.o_form_dirty) .o_field_widget[name="state"]:has(.o_arrow_button_current[data-value="confirmed"])' },
        { trigger: '.o_notebook .nav-link[name="sheet_sketches"]', run: 'click' },
        { trigger: '.meb_sheet_diagram', run() {
            if (document.documentElement.scrollWidth > window.innerWidth + 1) {
                throw new Error('Service totals and sketches must fit the screen');
            }
        } },
    ],
});
registry.category('web_tour.tours').add('meb_project_payment', {
    steps: () => [
        { trigger: '.o_meb_project button[name="action_receive_payment"]', run: 'click' },
        { trigger: '.modal .o_field_widget[name="project_id"]:contains(Browser Paid Almari)' },
        { trigger: '.modal .o_field_widget[name="journal_id"] input:value(Cash)' },
        { trigger: '.modal .o_field_widget[name="amount"] input', run: 'edit 1500' },
        { trigger: '.modal button[name="action_register"]', run: 'click' },
        { trigger: '.o_meb_project:not(.o_form_dirty) .o_field_widget[name="amount_balance"]:contains(500)' },
        { trigger: '.o_meb_project .nav-link[name="project_payments"]', run: 'click' },
        { trigger: '.o_meb_project .o_field_widget[name="payment_ids"] .o_data_row:nth-child(2)' },
    ],
});
registry.category('web_tour.tours').add('meb_project_add_visit', {
    steps: () => [
        { trigger: '.o_meb_project .o_field_widget[name="booking_ids"] .o_data_row' },
        { trigger: '.o_meb_project button[name="action_add_booking"]', run: 'click' },
        { trigger: '.o_meb_booking .o_field_widget[name="partner_id"]:contains(Keyboard Customer)' },
        { trigger: '.o_meb_booking .o_field_widget[name="carpenter_id"]:contains(Project Carpenter)' },
        { trigger: '.o_meb_booking .o_field_widget[name="job_detail"] input', run: 'edit Doors and shelves' },
        { trigger: '.meb_cutting_lines .o_field_x2many_list_row_add button', run: 'click' },
        { trigger: '.meb_cutting_lines .o_selected_row .o_data_cell[name="length_in"] input', run: 'edit 40' },
        { trigger: '.meb_cutting_lines .o_selected_row .o_data_cell[name="width_in"] input', run: 'edit 20' },
        { trigger: '.o_meb_booking button[name="action_confirm"]', run: 'click' },
        { trigger: '.o_meb_booking:not(.o_form_dirty) .o_field_widget[name="state"]:has(.o_arrow_button_current[data-value="confirmed"])' },
    ],
});
registry.category('web_tour.tours').add('meb_project_complete', {
    steps: () => [
        { trigger: '.o_meb_project .o_field_widget[name="booking_ids"] .o_data_row:nth-child(2)' },
        { trigger: '.o_meb_project button[name="action_complete_work"]', run: 'click' },
        { trigger: '.o_meb_project button[name="action_close"]', run: 'click' },
        { trigger: '.o_meb_project:not(.o_form_dirty) .o_field_widget[name="state"]:has(.o_arrow_button_current[data-value="closed"])' },
        { trigger: '.o_meb_project .nav-link[name="project_payments"]', run: 'click' },
        { trigger: '.o_meb_project .o_field_widget[name="payment_ids"] .o_list_table' },
        { trigger: '.o_meb_project .nav-link[name="project_bookings"]', run: 'click' },
        { trigger: '.o_meb_project .o_field_widget[name="booking_ids"] .o_data_row:first-child button[name="action_view_booking"]', run: 'click' },
        { trigger: '.o_meb_booking .alert-info:contains(This project is closed)' },
        { trigger: '.o_meb_booking .meb_order_jobs .o_list_table, .o_meb_booking .meb_cutting_lines .o_list_table', run() {
            if (this.anchor.querySelector('.o_field_x2many_list_row_add')) throw new Error('Closed project bookings must be read-only');
        } },
    ],
});
registry.category('web_tour.tours').add('meb_public_booking', {
    url:'/meb/booking',
    steps: () => [
        { trigger:'[name="customer_name"]', run:'edit Browser Customer' },
        { trigger:'[name="customer_phone"]', run:'edit 123 ext 4' },
        { trigger:'[name="customer_phone"]', run:'press Enter' },
        { trigger:'[name="cutting_list_type_id"]', run() { const el=this.anchor; el.value=el.options[1].value; el.dispatchEvent(new Event('change',{bubbles:true})); } },
        { trigger:'.meb_entry .meb_length', run:'edit 79.87' },
        { trigger:'.meb_entry .meb_width', run:'edit 19.87' },
        { trigger:'.meb_entry .meb_qty', run:'edit 6' },
        { trigger:'.meb_entry .meb_qty', run:'press Enter' },
        { trigger:'.meb_saved' },
        { trigger:'.meb_entry .meb_length', run:'edit 31.12' },
        { trigger:'.meb_entry .meb_width', run:'edit 19.87' },
        { trigger:'.meb_add', run:'click' },
        { trigger:'[name="size_unit"]', run() { this.anchor.value='mm'; this.anchor.dispatchEvent(new Event('change',{bubbles:true})); } },
        { trigger:'.meb_saved .meb_length:value(79.87)' },
        { trigger:'[name="size_unit"]', run() { this.anchor.value='cm'; this.anchor.dispatchEvent(new Event('change',{bubbles:true})); } },
        { trigger:'.meb_saved .meb_length:value(79.87)' },
        { trigger:'.meb_saved .meb_length_mm:contains(798.7)' },
        { trigger:'[name="size_unit"]', run() { this.anchor.value='inch'; this.anchor.dispatchEvent(new Event('change',{bubbles:true})); } },
        { trigger:'.meb_saved:last-child .meb_delete', run:'click' },
        { trigger:'.meb_total_panels:contains(6)' },
        { trigger:'.meb_submit', async run(actions) { this.anchor.focus(); await actions.press('ctrl+Enter'); } },
        { trigger:'.meb_success:not([hidden]) .meb_booking_number:contains(MEB/BK/)' },
    ],
});

registry.category('web_tour.tours').add('meb_backend_keyboard', {
    steps: () => [
        { trigger: '.meb_cutting_lines .o_list_table', run() {
            const list = this.anchor.closest('.o_list_renderer');
            if (list.scrollWidth > list.clientWidth + 1) throw new Error('Cutting list requires horizontal scrolling');
            const main = document.querySelector('.meb_booking_main').getBoundingClientRect();
            const totals = document.querySelector('.meb_booking_totals').getBoundingClientRect();
            if (totals.top < main.bottom - 1 && totals.left < main.right - 1) throw new Error('Pricing must be beside or below the cutting list');
        } },
        { trigger: '.o_data_row .o_data_cell[name="length_in"]', run: 'click' },
        { trigger: '.o_data_row .o_data_cell[name="length_in"] input', run: 'edit 20' },
        { trigger: '.o_form_view .o_field_widget[name="job_detail"]', run: 'click' },
        { trigger: '.o_data_row .o_data_cell[name="length_mm"]:contains(508)' },
        { trigger: '.o_field_widget[name="size_unit"] input[data-value="cm"]', run: 'click' },
        { trigger: '.o_list_renderer th[data-name="length_cm"]' },
        { trigger: '.o_data_row .o_data_cell[name="length_cm"]:contains(20)' },
        { trigger: '.o_data_row .o_data_cell[name="length_mm"]:contains(200)' },
        { trigger: '.o_field_widget[name="size_unit"] input[data-value="mm"]', run: 'click' },
        { trigger: '.o_data_row .o_data_cell[name="length_mm"]:contains(20)' },
        { trigger: '.o_data_row .o_data_cell[name="length_mm"]', run: 'click' },
        { trigger: '.o_data_row .o_data_cell[name="length_mm"] input', run: 'edit 50' },
        { trigger: '.o_form_view .o_field_widget[name="job_detail"]', run: 'click' },
        { trigger: '.o_field_widget[name="size_unit"] input[data-value="inch"]', run: 'click' },
        { trigger: '.o_data_row .o_data_cell[name="length_in"]:contains(50)' },
        { trigger: '.o_data_row .o_data_cell[name="length_mm"]:contains(1,270)' },
        { trigger: '.o_form_view button[name="action_confirm"]', run: 'press Alt+q' },
        { trigger: '.o_form_view button[name="action_complete_work"]', run: 'press Alt+w' },
        { trigger: '.o_field_widget[name="work_done"] input:checked' },
        { trigger: '.o_notebook .nav-link[name="sheet_sketches"]', run: 'click' },
        { trigger: '.o_meb_cutting_plan .meb_sheet_diagram' },
    ],
});

registry.category('web_tour.tours').add('meb_mobile_cutting', {
    steps: () => [
        { trigger: '.meb_cutting_lines .o_data_row', run() {
            const list = this.anchor.closest('.o_list_renderer');
            if (list.scrollWidth > list.clientWidth + 1) throw new Error('Mobile cutting list overflows horizontally');
        } },
        { trigger: '.o_field_widget[name="size_unit"] input[data-value="cm"]', run: 'click' },
        { trigger: '.meb_cutting_lines .o_data_row .o_data_cell[name="length_cm"]', run: 'click' },
        { trigger: '.meb_cutting_lines .o_data_cell[name="length_cm"] input', run: 'edit 127' },
        { trigger: '.meb_cutting_lines .o_data_cell[name="qty"] input', run: 'edit 2' },
        { trigger: '.meb_cutting_lines .o_field_x2many_list_row_add button', run: 'click' },
        { trigger: '.meb_cutting_lines .o_data_row:nth-child(2).o_selected_row .o_data_cell[name="length_cm"] input', run: 'edit 80' },
        { trigger: '.meb_cutting_lines .o_data_row:nth-child(2).o_selected_row .o_data_cell[name="width_cm"] input', run: 'edit 40' },
        { trigger: '.meb_cutting_lines .o_data_row:nth-child(2).o_selected_row .o_data_cell[name="qty"] input', run: 'edit 3' },
        { trigger: '.meb_cutting_lines .o_data_row:nth-child(2).o_selected_row .o_data_cell[name="sheet_product_id"] input:value(Sample Sheet)' },
        { trigger: 'body:not(:has(.modal)) .o_form_view button[name="action_confirm"]', run: 'click' },
        { trigger: '.o_meb_booking:not(.o_form_dirty) .o_field_widget[name="state"]:has(.o_arrow_button_current[data-value="confirmed"])' },
    ],
});

registry.category('web_tour.tours').add('meb_sheet_defaults', {
    steps: () => [
        ...[1, 2, 3].flatMap(row => [
            { trigger: '.meb_cutting_lines .o_field_x2many_list_row_add button', run: 'click' },
            { trigger: `.meb_cutting_lines .o_data_row:nth-child(${row}) .o_data_cell[name="length_in"] input`, run: 'edit 40' },
            { trigger: `.meb_cutting_lines .o_data_row:nth-child(${row}) .o_data_cell[name="width_in"] input`, run: 'edit 20' },
            { trigger: `.meb_cutting_lines .o_data_row:nth-child(${row}) .o_data_cell[name="sheet_product_id"] input:value(${row === 3 ? 'UV Sheet' : 'LCB'})` },
            ...(row === 2 ? [
                { trigger: '.meb_cutting_lines .o_selected_row .o_data_cell[name="sheet_product_id"] input', run: 'edit UV Sheet' },
                { trigger: '.o-autocomplete--dropdown-item:contains(UV Sheet)', run: 'click' },
            ] : []),
        ]),
        { trigger: '.o_form_view button[name="action_confirm"]', run: 'click' },
        { trigger: '.o_meb_booking:not(.o_form_dirty) .o_field_widget[name="state"]:has(.o_arrow_button_current[data-value="confirmed"])' },
    ],
});

registry.category('web_tour.tours').add('meb_booking_contacts', {
    steps: () => [
        { trigger: '.o_field_widget[name="partner_id"] input', run: 'edit New Shop Customer' },
        { trigger: '.o_m2o_dropdown_option_create', run: 'click' },
        { trigger: '.o_field_widget[name="partner_id"] input:value(New Shop Customer)' },
        { trigger: '.o_field_widget[name="customer_phone"] input', run: 'edit shop 555 ext 2' },
        { trigger: '.o_field_widget[name="carpenter_id"] input', run() {
            this.anchor.focus();
            this.anchor.value = 'New Shop Carpenter';
            this.anchor.dispatchEvent(new Event('input', { bubbles: true }));
        } },
        { trigger: '.o_m2o_dropdown_option_create', run: 'click' },
        { trigger: '.o_field_widget[name="carpenter_id"] input:value(New Shop Carpenter)' },
        { trigger: '.o_form_view button[name="action_confirm"]', run: 'click' },
        { trigger: '.o_meb_booking:not(.o_form_dirty) .o_field_widget[name="state"]:has(.o_arrow_button_current[data-value="confirmed"])' },
    ],
});

for (const [role, field, page] of [
    ['customer', 'meb_customer_order_ids', 'meb_customer_record'],
    ['carpenter', 'meb_carpenter_order_ids', 'meb_carpenter_jobs'],
]) {
    registry.category('web_tour.tours').add(`meb_${role}_order_details`, {
        steps: () => [
            { trigger: `.o_list_view .o_data_row .o_data_cell[name="name"]:contains(New Shop ${role === 'customer' ? 'Customer' : 'Carpenter'})`, run: 'click' },
            { trigger: '.o_meb_contact .o_field_widget[name="meb_balance"]' },
            { trigger: `.o_notebook .nav-link[name="${page}"].active` },
            { trigger: `.o_field_widget[name="${field}"] .o_data_row .o_data_cell[name="order_job_count"]` },
            { trigger: `.o_field_widget[name="${field}"] .o_data_cell[name="order_balance"]` },
            { trigger: '.o_notebook .nav-link[name="meb_credit_history"]', run: 'click' },
            { trigger: '.o_field_widget[name="meb_payment_ids"] .o_list_table' },
            { trigger: `.o_notebook .nav-link[name="${page}"]`, run: 'click' },
            { trigger: `.o_field_widget[name="${field}"] button[name="action_view_booking"]`, run: 'click' },
            { trigger: '.o_meb_booking .o_field_widget[name="partner_id"] input:value(New Shop Customer)' },
        ],
    });
}

const selectProjectContacts = () => [
    { trigger: '.o_widget_meb_project_picker', run() {
        const form = this.anchor.closest('.o_meb_booking');
        if (!this.anchor.querySelector('.meb_check_projects').disabled) {
            throw new Error('Project selection must wait for both contacts');
        }
        if (form.querySelector('.o_field_widget[name="carpenter_id"]').getBoundingClientRect().top >=
            form.querySelector('.o_field_widget[name="partner_id"]').getBoundingClientRect().top) {
            throw new Error('Carpenter must appear before customer');
        }
        if (form.querySelector('.nav-link[name="payments"], .nav-link[name="other_details"]')) {
            throw new Error('Removed booking tabs are still present');
        }
    } },
    { trigger: '.o_field_widget[name="carpenter_id"] input', run: 'edit Picker Carpenter' },
    { trigger: '.o-autocomplete--dropdown-item:contains(Picker Carpenter), .modal .o_kanban_record:contains(Picker Carpenter)', run: 'click' },
    { trigger: '.o_field_widget[name="partner_id"] input', run: 'edit Picker Customer' },
    { trigger: '.o-autocomplete--dropdown-item:contains(Picker Customer), .modal .o_kanban_record:contains(Picker Customer)', run: 'click' },
];

const addSecondJob = () => [
    { trigger: '.o_meb_booking .nav-link[name="booking_jobs"]', run: 'click' },
    { trigger: '.meb_jobs_actions .btn-primary:not(:disabled)', run: 'click' },
    { trigger: '.meb_job_toggle:contains(Job 2)[aria-expanded="true"]:not(:disabled)' },
    { trigger: '.meb_job_body .o_field_widget[name="size_unit"] input[data-value="cm"]', run: 'click' },
    { trigger: '.meb_job_body th[data-name="length_cm"]' },
    { trigger: '.meb_job_body .o_field_widget[name="job_detail"] input', run: 'edit Front panels' },
    { trigger: '.meb_job_body .meb_cutting_lines .o_field_x2many_list_row_add button', run: 'click' },
    { trigger: '.meb_job_body .meb_cutting_lines .o_selected_row .o_data_cell[name="length_cm"] input', run: 'edit 20' },
    { trigger: '.meb_job_body .meb_cutting_lines .o_selected_row .o_data_cell[name="width_cm"] input', run: 'edit 10' },
    { trigger: '.meb_job_body button[name="action_confirm"]', run: 'click' },
    { trigger: '.meb_job_toggle:contains(Front panels):contains(Confirmed)' },
    { trigger: '.meb_order_totals .o_field_widget[name="order_total"]' },
];

registry.category('web_tour.tours').add('meb_continue_project', {
    steps: () => [
        ...selectProjectContacts(),
        { trigger: '.meb_check_projects:not(:disabled)', run: 'click' },
        { trigger: '.modal .o_data_row .o_list_record_selector input', run: 'click' },
        { trigger: '.modal .o_select_button:not(:disabled)', run: 'click' },
        { trigger: '.modal button:contains(Continue Existing Booking)', run: 'click' },
        { trigger: 'body:not(:has(.modal)) .o_meb_booking .nav-link[name="booking_jobs"].active' },
        ...addSecondJob(),
    ],
});

registry.category('web_tour.tours').add('meb_continue_earlier_booking', {
    steps: () => [
        ...selectProjectContacts(),
        { trigger: '.meb_check_projects:not(:disabled)', run: 'click' },
        { trigger: '.modal .o_data_row:contains(Earlier Kitchen), .modal .o_kanban_record:contains(Earlier Kitchen)', run() {
            const records = this.anchor.closest('.modal').querySelectorAll('.o_data_row, .o_kanban_record:not(.o_kanban_ghost)');
            if (records.length !== 2) throw new Error('Only matching original bookings may appear');
            (this.anchor.querySelector('.o_list_record_selector input') || this.anchor).click();
        } },
        { trigger: '.modal .o_select_button:not(:disabled), .modal button:contains(Continue Existing Booking)', run() {
            if (this.anchor.classList.contains('o_select_button')) this.anchor.click();
        } },
        { trigger: '.modal button:contains(Continue Existing Booking)', run: 'click' },
        { trigger: 'body:not(:has(.modal)) .o_meb_booking .o_field_widget[name="job_detail"] input:value(Earlier Kitchen)' },
        ...addSecondJob(),
    ],
});

registry.category('web_tour.tours').add('meb_keep_new_booking', {
    steps: () => [
        ...selectProjectContacts(),
        { trigger: '.o_field_widget[name="job_detail"] input', run: 'edit Keep these unsaved entries' },
        { trigger: '.meb_check_projects', run: 'click' },
        { trigger: '.modal .o_data_row .o_list_record_selector input', run: 'click' },
        { trigger: '.modal .o_select_button:not(:disabled)', run: 'click' },
        { trigger: '.modal button:contains(Keep Editing)', run: 'click' },
        { trigger: 'body:not(:has(.modal)) .o_field_widget[name="job_detail"] input:value(Keep these unsaved entries)' },
        { trigger: '.meb_check_projects', run: 'click' },
        { trigger: '.modal .o_form_button_cancel:contains(Keep New Booking)', run: 'click' },
        { trigger: 'body:not(:has(.modal)) .o_field_widget[name="job_detail"] input:value(Keep these unsaved entries)' },
        { trigger: '.o_form_button_cancel', run: 'click' },
        { trigger: '.o_list_view' },
    ],
});

registry.category('web_tour.tours').add('meb_mobile_project_picker', {
    steps: () => [
        { trigger: '.o_field_widget[name="job_detail"] input', run: 'edit Phone visit' },
        { trigger: '.meb_check_projects:not(:disabled)', run: 'click' },
        { trigger: '.modal .o_kanban_record:contains(Active Kitchen)', run() {
            if (this.anchor.closest('.o_kanban_renderer').querySelectorAll('.o_kanban_record:not(.o_kanban_ghost)').length !== 1) {
                throw new Error('The picker must show one original booking per order');
            }
            if (!this.anchor.textContent.includes('Total:') || !this.anchor.textContent.includes('Due:')) {
                throw new Error('Booking cards must show total and balance');
            }
        } },
        { trigger: '.modal .o_kanban_record:contains(Active Kitchen)', run: 'click' },
        { trigger: '.modal button:contains(Continue Existing Booking)', run: 'click' },
        { trigger: 'body:not(:has(.modal)) .o_meb_booking .meb_order_totals', run() {
            if (document.documentElement.scrollWidth > window.innerWidth + 1) throw new Error('Booking overflows the phone screen');
        } },
    ],
});

registry.category('web_tour.tours').add('meb_accordion_booking_controls', {
    steps: () => [
        { trigger: '.meb_job_toggle:contains(Job 2)', run: 'click' },
        { trigger: '.meb_job_toggle:contains(Job 2)[aria-expanded="true"]:not(:disabled)' },
        { trigger: '.meb_job_body .o_field_widget[name="size_unit"] input[data-value="cm"]', run: 'click' },
        { trigger: '.meb_job_body th[data-name="length_cm"]' },
        { trigger: '.meb_job_body .o_field_widget[name="job_detail"] input', run: 'edit Second job shared editor' },
        { trigger: '.meb_job_body .meb_cutting_lines .o_field_x2many_list_row_add button', run: 'click' },
        { trigger: '.meb_job_body .meb_cutting_lines .o_selected_row .o_data_cell[name="length_cm"] input', run: 'edit 20' },
        { trigger: '.meb_job_body .meb_cutting_lines .o_selected_row .o_data_cell[name="width_cm"] input', run: 'edit 10' },
        { trigger: '.meb_job_body .meb_cutting_lines .o_selected_row .o_data_cell[name="qty"] input', run: 'edit 2' },
        { trigger: '.meb_job_body .meb_extra_charges .o_field_x2many_list_row_add button', run: 'click' },
        { trigger: '.meb_job_body .meb_extra_charges .o_data_cell[name="name"] input', run: 'edit Shared extra charge' },
        { trigger: '.meb_job_body .meb_extra_charges .o_data_cell[name="rate"] input', run: 'edit 50' },
        { trigger: '.meb_job_save:not(:disabled)', run: 'click' },
        { trigger: '.meb_job_toggle:contains(Second job shared editor):contains(2 panels)' },
        { trigger: '.meb_job_body .nav-link[name="sheet_sketches"]', run: 'click' },
        { trigger: '.meb_job_body .o_meb_cutting_plan .meb_sheet_diagram', run() {
            if (!this.anchor.alt.includes('Sheet 1:')) throw new Error('Accordion must use the booking sketch viewer');
        } },
        { trigger: '.meb_job_body .nav-link[name="pricing"]', run: 'click' },
        { trigger: '.meb_job_body .o_field_widget[name="pricelist_id"]' },
        { trigger: '.meb_job_body .nav-link:contains(Images / PDF)', run: 'click' },
        { trigger: '.meb_job_body .o_field_widget[name="attachment_ids"]' },
        { trigger: '.meb_job_toggle:contains(Job 1)', run: 'click' },
        { trigger: '.meb_job_toggle:contains(Job 1)[aria-expanded="true"]:not(:disabled)' },
        { trigger: '.meb_job_body .meb_cutting_lines .o_data_row .o_data_cell[name="length_in"]:contains(40)' },
        { trigger: '.meb_job_toggle:contains(Job 2)', run: 'click' },
        { trigger: '.meb_job_toggle:contains(Job 2)[aria-expanded="true"]:not(:disabled)' },
        { trigger: '.meb_job_body .meb_cutting_lines .o_data_row .o_data_cell[name="length_cm"]:contains(20)' },
        { trigger: '.meb_job_body .o_field_widget[name="charges_amount"]:contains(50)' },
        { trigger: '.meb_job_body button[name="action_confirm"]', run: 'click' },
        { trigger: '.meb_job_toggle:contains(Second job shared editor):contains(Confirmed)', run() {
            if (document.querySelectorAll('.meb_job_card').length !== 2) throw new Error('Confirm must keep the booking accordion open');
            if (document.documentElement.scrollWidth > window.innerWidth + 1) throw new Error('Accordion must fit the screen');
        } },
    ],
});

registry.category('web_tour.tours').add('meb_toolbar_status_and_sheet_tabs', {
    steps: () => [
        { trigger: '.o_meb_booking button[name="action_confirm"]', run() {
            for (const name of ['action_create_invoice', 'action_register_advance', 'action_view_invoices', 'action_view_payments']) {
                if ([...document.querySelectorAll(`button[name="${name}"]`)].some(el => el.getClientRects().length)) {
                    throw new Error(`Draft booking must not show ${name}`);
                }
            }
            this.anchor.click();
        } },
        { trigger: 'button[name="action_register_advance"]' },
        { trigger: 'button[name="action_create_invoice"]', run() {
            const buttons = [...document.querySelectorAll('.o_statusbar_buttons button')].filter(el => el.getClientRects().length).map(el => el.name);
            const actions = ['action_register_advance', 'action_create_invoice', 'action_complete_work', 'action_print_cutlist'];
            if (actions.some((name, i) => !buttons.includes(name) || (i && buttons.indexOf(name) < buttons.indexOf(actions[i - 1])))) {
                throw new Error('Confirmed job actions must follow the payment, invoice, work and print workflow');
            }
            if (document.querySelector('.oe_stat_button[name="action_view_invoices"]')) throw new Error('Empty invoice button must stay hidden');
        } },
        { trigger: '.meb_more_actions', run: 'click' },
        { trigger: '.dropdown-menu button[name="action_create_sale_order"]', run() {
            for (const name of ['action_create_sale_order', 'action_export_csv', 'action_reset_draft', 'action_cancel']) {
                if (!document.querySelector(`.dropdown-menu button[name="${name}"]`)) throw new Error('Secondary actions must be available in More');
            }
        } },
        { trigger: '.nav-link[name="sheet_sketches"]', run: 'click' },
        { trigger: '.meb_sheet_requirements tbody tr' },
        { trigger: '.meb_sheet_tabs .nav-link[name^="sheet_"]' },
        { trigger: '.meb_sheet_diagram', run() {
            if (document.querySelector('.meb_piece_diagram')) throw new Error('Sketches must show full sheets without separate piece diagrams');
            if (!document.querySelector('.o_meb_cutting_plan').textContent.includes('Saw cut: 5 mm')) throw new Error('New jobs must use the 5 mm saw width');
        } },
    ],
});
