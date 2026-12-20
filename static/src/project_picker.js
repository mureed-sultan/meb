import { Component, t, useProps } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { useService } from '@web/core/utils/hooks';
import { _t } from '@web/core/l10n/translation';
import { ConfirmationDialog } from '@web/core/confirmation_dialog/confirmation_dialog';
import { SelectCreateDialog } from '@web/views/view_dialogs/select_create_dialog';

class BookingPickerDialog extends SelectCreateDialog {
    static template = 'meb.ProjectPickerDialog';
}

export class ProjectPicker extends Component {
    static template = 'meb.ProjectPicker';
    props = useProps({ record: t.object(), readonly: t.boolean() });

    setup() {
        this.dialog = useService('dialog');
        this.action = useService('action');
        this.orm = useService('orm');
    }

    async checkProjects() {
        const record = this.props.record;
        await record.getChanges();
        const { carpenter_id, partner_id, company_id } = record.data;
        if (!carpenter_id || !partner_id || record.resId) { return; }
        this.dialog.add(BookingPickerDialog, {
            title: _t('Continue an Existing Booking'), resModel: 'meb.customer.booking.form', noCreate: true,
            domain: [['carpenter_id', '=', carpenter_id.id], ['partner_id', '=', partner_id.id],
                ['company_id', '=', company_id.id], ['is_job', '=', false], ['project_closed', '=', false],
                ['state', '!=', 'cancel']],
            context: { ...record.context, list_view_ref: 'meb.view_booking_project_picker_list',
                kanban_view_ref: 'meb.view_booking_project_picker_kanban' },
            onSelected: async ([bookingId]) => {
                const open = async () => {
                    const action = await this.orm.call('meb.customer.booking.form', 'action_open_order', [[bookingId]]);
                    await record.discard();
                    await this.action.doAction(action, { clearBreadcrumbs: true });
                };
                if (await record.isDirty()) {
                    this.dialog.add(ConfirmationDialog, {
                        title: _t('Continue Existing Booking'),
                        body: _t('Opening the existing booking will close this unsaved new booking. Its entered details will not be saved.'),
                        confirmLabel: _t('Continue Existing Booking'), cancelLabel: _t('Keep Editing'),
                        confirm: open, cancel: () => {},
                    });
                } else {
                    await open();
                }
            },
        });
    }
}

registry.category('view_widgets').add('meb_project_picker', { component: ProjectPicker });
