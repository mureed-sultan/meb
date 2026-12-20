import { Component, t, useProps } from '@odoo/owl';
import { registry } from '@web/core/registry';
import { Notebook } from '@web/core/notebook/notebook';
import { standardFieldProps } from '@web/views/fields/standard_field_props';

class MebCuttingSheet extends Component {
    static template = 'meb.CuttingSheet';
    props = useProps({ board: t.object(), plan: t.object(), number: t.number() });
    dimension(mm) { return `${Number(mm.toFixed(3))} mm`; }
}

export class MebCuttingPlan extends Component {
    static template = 'meb.CuttingPlan';
    static components = { Notebook };
    props = useProps(standardFieldProps);
    get plans() { return this.props.record.data[this.props.name] || []; }
    dimension(mm) { return `${Number(mm.toFixed(3))} mm`; }
    get pages() {
        return this.plans.flatMap(plan => (plan.sheets || []).map((board, index) => ({
            id: `${plan.product_id}_${index}`, name: `sheet_${plan.product_id}_${index}`,
            title: `${plan.name} - Sheet ${index + 1}`, Component: MebCuttingSheet,
            props: { board, plan, number: index + 1 },
        })));
    }
}

registry.category('fields').add('meb_cutting_plan', {
    component: MebCuttingPlan,
    supportedTypes: ['json'],
});
