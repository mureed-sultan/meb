import { registry } from '@web/core/registry';
import { X2ManyField, x2ManyField } from '@web/views/fields/x2many/x2many_field';

class CuttingLines extends X2ManyField {
    setup() {
        super.setup();
        const addInLine = this.addInLine;
        // Read the default after Odoo has finished updating the previous row.
        this.addInLine = params => addInLine({ ...params, context: {
            ...params.context,
            default_sheet_product_id: this.props.record.data.next_sheet_product_id?.id || false,
        } });
    }
}

registry.category('fields').add('meb_cutting_lines', { ...x2ManyField, component: CuttingLines });
