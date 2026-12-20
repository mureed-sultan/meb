import { Component, onWillStart, proxy, t, useProps } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useBus, useService } from '@web/core/utils/hooks';
import { CallbackRecorder, useSetupAction } from '@web/search/action_hook';
import { View, getDefaultConfig } from '@web/views/view';
import { useSubEnv } from '@web/owl2/utils';
import { FormController } from '@web/views/form/form_controller';
import { formView } from '@web/views/form/form_view';
import { FileInput } from '@web/core/file_input/file_input';
import { Many2XBinary } from '@web/views/fields/many2x_binary/many2x_binary';
import { Many2ManyBinaryField, many2ManyBinaryField } from '@web/views/fields/many2many_binary/many2many_binary_field';
import { Dropdown } from '@web/core/dropdown/dropdown';
import { ViewButton } from '@web/views/view_button/view_button';
import { _t } from '@web/core/l10n/translation';

export class BookingActions extends Component {
    static template = 'meb.BookingActions';
    static components = { Dropdown, ViewButton };
    props = useProps({ record: t.object(), readonly: t.boolean() });

    get actions() {
        const record = this.props.record;
        if (!record.resId) return [];
        const job = record.data;
        const overview = job.project_id && !job.is_job && !record.context.meb_job_form;
        return [
            !overview && job.state === 'confirmed' && !job.sale_order_id && { name: 'action_create_sale_order', label: _t('Create Sales Order') },
            (overview ? job.order_panels : job.total_panels) && { name: 'action_export_csv', label: _t('Export CSV') },
            !overview && ['cancel', 'confirmed'].includes(job.state) && !job.sale_order_id && !job.invoice_count && !job.payment_count && { name: 'action_reset_draft', label: _t('Reset to Draft') },
            !overview && !['cancel', 'done'].includes(job.state) && !job.payment_count && !job.invoice_posted && { name: 'action_cancel', label: _t('Cancel Job') },
        ].filter(Boolean);
    }
}

registry.category('view_widgets').add('meb_booking_actions', { component: BookingActions });

export class BookingFileInput extends FileInput {
    setup() {
        super.setup();
        this.notification = useService('notification');
    }

    async onFileInputChange() {
        const input = this.fileInputRef();
        const files = [...input.files];
        if (files.length > 5 || files.some(file => file.size > 20 * 1024 * 1024 || !['image/jpeg', 'image/png', 'image/webp', 'application/pdf'].includes(file.type)) ||
            files.reduce((total, file) => total + file.size, 0) > 60 * 1024 * 1024) {
            this.notification.add('Choose up to five image or PDF files, under 20 MB each and 60 MB combined.', { type: 'warning' });
            input.value = '';
            return;
        }
        return super.onFileInputChange();
    }
}

class BookingBinary extends Many2XBinary {
    static components = { ...Many2XBinary.components, FileInput: BookingFileInput };
}

class BookingFiles extends Many2ManyBinaryField {
    static components = { Many2XBinary: BookingBinary };
}

registry.category('fields').add('meb_booking_files', { ...many2ManyBinaryField, component: BookingFiles });

class BookingFormController extends FormController {
    async saveJobs() {
        const proms = [];
        this.model.bus.trigger('MEB:SAVE_JOBS', { proms });
        return !(await Promise.all(proms)).includes(false);
    }

    async save(params) {
        return await super.save(params) && await this.saveJobs();
    }

    async beforeExecuteActionButton(params) {
        return await super.beforeExecuteActionButton(params) !== false && await this.saveJobs();
    }

    async afterExecuteActionButton(params) {
        await super.afterExecuteActionButton(params);
        await this.props.onSave(this.model.root, params);
    }
}

registry.category('views').add('meb_booking_form', { ...formView, Controller: BookingFormController });

export class BookingJobs extends Component {
    static template = 'meb.BookingJobs';
    static components = { View };
    props = useProps({ record: t.object(), readonly: t.boolean() });

    setup() {
        this.orm = useService('orm');
        this.action = useService('action');
        this.notification = useService('notification');
        this.beforeJobLeave = new CallbackRecorder();
        useSubEnv({ config: getDefaultConfig() });
        this.state = proxy({ jobs: [], expandedId: null, loading: true, busy: false, locked: false });
        onWillStart(() => this.reload());
        useSetupAction({ beforeLeave: () => this.saveCurrentJob() });
        useBus(this.props.record.model.bus, 'MEB:SAVE_JOBS', ({ detail }) => detail.proms.push(this.saveCurrentJob()));
    }

    async reload() {
        try {
            const parent = this.props.record.data;
            const domain = parent.project_id ? [['project_id', '=', parent.project_id.id]] : [['id', '=', this.props.record.resId]];
            this.state.jobs = await this.orm.searchRead('meb.customer.booking.form', domain,
                ['id', 'job_number', 'job_detail', 'state', 'total_panels'], { order: 'id' });
            this.state.locked = parent.project_closed;
            if (!this.state.jobs.some(job => job.id === this.state.expandedId)) this.state.expandedId = this.state.jobs[0]?.id || null;
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.loading = false;
        }
    }

    get jobViewProps() {
        if (this._jobViewProps?.resId !== this.state.expandedId) {
            this._jobViewProps = {
                type: 'form', resModel: 'meb.customer.booking.form', resId: this.state.expandedId,
                display: { controlPanel: false }, preventCreate: true,
                readonly: this.props.readonly,
                context: { ...this.props.record.context, form_view_ref: 'meb.view_booking_form', meb_job_form: true, meb_inline_job: true },
                className: 'meb_inline_job', __beforeLeave__: this.beforeJobLeave,
                onSave: async () => {
                    await this.props.record.load();
                    await this.reload();
                },
            };
        }
        return this._jobViewProps;
    }

    statusLabel(state) {
        return { draft: 'Draft', confirmed: 'Confirmed', ordered: 'Ordered', invoiced: 'Invoiced', done: 'Done', cancel: 'Cancelled' }[state];
    }

    notifyError(error) {
        this.notification.add(error.message || 'Unable to update this job.', { type: 'danger' });
    }

    async saveCurrentJob() {
        for (const callback of this.beforeJobLeave.callbacks) {
            if (await callback() === false) return false;
        }
        return true;
    }

    async saveParent() {
        if (!(await this.props.record.save()) || !(await this.saveCurrentJob())) return false;
        return true;
    }

    async saveJob() {
        if (this.state.busy) return;
        this.state.busy = true;
        try {
            if (await this.saveParent()) await this.reload();
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.busy = false;
        }
    }

    async toggleJob(ev) {
        if (this.state.busy) return;
        const id = Number(ev.currentTarget.dataset.jobId);
        this.state.busy = true;
        try {
            if (!(await this.saveParent())) return;
            this.state.expandedId = this.state.expandedId === id ? null : id;
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.busy = false;
        }
    }

    async addJob() {
        if (this.state.busy || this.state.locked) return;
        this.state.busy = true;
        try {
            if (!(await this.saveParent())) return;
            const id = await this.orm.call('meb.customer.booking.form', 'action_add_job_inline', [[this.props.record.resId]]);
            await this.props.record.load();
            await this.reload();
            this.state.expandedId = id;
        } catch (error) {
            this.notifyError(error);
        } finally {
            this.state.busy = false;
        }
    }

    async printJob(ev) {
        const jobId = Number(ev.currentTarget.dataset.jobId);
        const method = ev.currentTarget.dataset.method;
        try {
            if (!(await this.saveParent())) return;
            const action = await this.orm.call('meb.customer.booking.form', method, [[jobId]]);
            await this.action.doAction(action);
        } catch (error) {
            this.notifyError(error);
        }
    }

    async printAll() {
        try {
            if (!(await this.saveParent())) return;
            const action = await this.orm.call('meb.customer.booking.form', 'action_print_booking', [[this.props.record.resId]]);
            await this.action.doAction(action);
        } catch (error) {
            this.notifyError(error);
        }
    }
}

registry.category('view_widgets').add('meb_booking_jobs', { component: BookingJobs });
