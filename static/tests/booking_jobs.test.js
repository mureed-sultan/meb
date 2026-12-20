import { Component, EventBus, useProps, xml } from '@odoo/owl';
import { expect, test } from '@odoo/hoot';
import { animationFrame } from '@odoo/hoot-mock';
import { click } from '@odoo/hoot-dom';
import { mountWithCleanup, patchWithCleanup } from '@web/../tests/web_test_helpers';
import { defineMailModels } from '@mail/../tests/mail_test_helpers';
import { BookingJobs, BookingFileInput, BookingActions } from '@meb/booking_jobs';
import { FileInput } from '@web/core/file_input/file_input';
import { registry } from '@web/core/registry';
import { FormController } from '@web/views/form/form_controller';

defineMailModels();
const reloadJobs = BookingJobs.prototype.reload;

class JobView extends Component {
    static template = xml`<div class="test_job_view" t-out="this.props.resId"/>`;
    props = useProps();
}

async function mountJobs() {
    patchWithCleanup(BookingJobs, { components: { View: JobView } });
    patchWithCleanup(BookingJobs.prototype, {
        async reload() {
            this.state.jobs = [
                { id: 1, job_number: 1, job_detail: 'First job', state: 'confirmed', total_panels: 2 },
                { id: 2, job_number: 2, job_detail: 'Second job', state: 'draft', total_panels: 1 },
            ];
            this.state.expandedId = 1;
            this.state.loading = false;
        },
    });
    return mountWithCleanup(BookingJobs, {
        noMainContainer: true,
        props: { record: { resId: 1, context: { allowed_company_ids: [1] }, model: { bus: new EventBus() },
            save: async () => true, load: async () => {} }, readonly: false },
    });
}

test('accordion mounts the shared booking form for the selected job', async () => {
    const widget = await mountJobs();
    expect('.meb_job_card').toHaveCount(2);
    expect('.test_job_view').toHaveText('1');
    expect(widget.jobViewProps.context).toEqual({ allowed_company_ids: [1],
        form_view_ref: 'meb.view_booking_form', meb_job_form: true, meb_inline_job: true });
    expect(widget.jobViewProps.context.form_view_ref).toBe('meb.view_booking_form');
    expect(widget.jobViewProps).toBe(widget.jobViewProps);

    widget.beforeJobLeave.add(widget, async () => { expect.step('saved'); return true; });
    await click('.meb_job_toggle[data-job-id="2"]');
    await animationFrame();
    expect.verifySteps(['saved']);
    expect('.test_job_view').toHaveText('2');
    expect(widget.jobViewProps.resId).toBe(2);
});

test('invalid job edits block collapse, adding jobs and printing', async () => {
    const widget = await mountJobs();
    widget.beforeJobLeave.add(widget, async () => false);
    const controller = registry.category('views').get('meb_booking_form').Controller;
    expect(await controller.prototype.saveJobs.call({ model: widget.props.record.model })).toBe(false);
    await click('.meb_job_toggle[data-job-id="2"]');
    await animationFrame();
    expect(widget.state.expandedId).toBe(1);
    expect('.test_job_view').toHaveText('1');
    await widget.addJob();
    await widget.printAll();
    expect(widget.state.jobs).toHaveLength(2);
    expect(widget.state.busy).toBe(false);
    expect('.meb_job_toggle[data-job-id="1"]').toHaveAttribute('aria-expanded', 'true');
});

test('switching jobs saves both forms without an extra parent reload', async () => {
    const widget = await mountJobs();
    widget.props.record.save = async () => { expect.step('booking saved'); return true; };
    widget.props.record.load = async () => { expect.step('booking reloaded'); };
    widget.beforeJobLeave.add(widget, async () => { expect.step('job saved'); return true; });
    await click('.meb_job_toggle[data-job-id="2"]');
    await animationFrame();
    expect.verifySteps(['booking saved', 'job saved']);
    expect('.test_job_view').toHaveText('2');
});

test('job list reuses the loaded project and closed status', async () => {
    const widget = await mountJobs();
    widget.props.record.data = { project_id: { id: 7 }, project_closed: true };
    widget.orm = {
        async searchRead(model, domain) {
            expect(model).toBe('meb.customer.booking.form');
            expect(domain).toEqual([['project_id', '=', 7]]);
            return widget.state.jobs;
        },
    };
    await reloadJobs.call(widget);
    expect(widget.state.locked).toBe(true);
});

test('shared booking uploader keeps image/PDF batch limits', async () => {
    patchWithCleanup(FileInput.prototype, { async onFileInputChange() { expect.step('upload'); } });
    const file = (size = 1, type = 'application/pdf') => ({ size, type });
    const mb = 1024 * 1024;
    const input = { files: [file(20 * mb), file(20 * mb), file(20 * mb)], value: 'selected' };
    const uploader = { fileInputRef: () => input, notification: { add() { expect.step('rejected'); } } };
    await BookingFileInput.prototype.onFileInputChange.call(uploader);
    expect.verifySteps(['upload']);
    for (const files of [[file(20 * mb + 1)], Array(6).fill(file()), Array(4).fill(file(16 * mb)), [file(1, 'text/html')]]) {
        input.files = files;
        input.value = 'selected';
        await BookingFileInput.prototype.onFileInputChange.call(uploader);
        expect(input.value).toBe('');
    }
    expect.verifySteps(['rejected', 'rejected', 'rejected', 'rejected']);
});

test('booking actions save booking details before validating the open job', async () => {
    patchWithCleanup(FormController.prototype, {
        async save() { expect.step('booking'); return true; },
        async beforeExecuteActionButton() { expect.step('booking action'); return true; },
    });
    const controller = registry.category('views').get('meb_booking_form').Controller;
    const parent = { async saveJobs() { expect.step('job'); return false; } };
    expect(await controller.prototype.save.call(parent, {})).toBe(false);
    expect.verifySteps(['booking', 'job']);
    expect(await controller.prototype.beforeExecuteActionButton.call(parent, {})).toBe(false);
    expect.verifySteps(['booking action', 'job']);
});

test('More menu keeps secondary actions appropriate to the job status', () => {
    const record = { resId: 1, context: {}, data: { state: 'draft', total_panels: 1 } };
    const actions = () => Object.getOwnPropertyDescriptor(BookingActions.prototype, 'actions').get.call({ props: { record } }).map(action => action.name);
    expect(actions()).toEqual(['action_export_csv', 'action_cancel']);
    record.data.state = 'confirmed';
    expect(actions()).toEqual(['action_create_sale_order', 'action_export_csv', 'action_reset_draft', 'action_cancel']);
    record.data.state = 'invoiced';
    record.data.payment_count = 1;
    expect(actions()).toEqual(['action_export_csv']);
    record.data.project_id = [1, 'Booking'];
    record.data.order_panels = 2;
    expect(actions()).toEqual(['action_export_csv']);
    record.resId = false;
    expect(actions()).toEqual([]);
});
