import { Interaction } from '@web/public/interaction';
import { registry } from '@web/core/registry';

export class CarpenterDashboard extends Interaction {
    static selector = '.o_meb_carpenter_portal';
    dynamicContent = {
        '[name="q"]': { 't-on-input': this.filterOrders },
        '[name="status"]': { 't-on-change': this.filterOrders },
    };

    setup() { this.filterOrders(); }

    filterOrders() {
        const query = (this.el.querySelector('[name="q"]')?.value || '').trim().toLocaleLowerCase();
        const status = this.el.querySelector('[name="status"]')?.value || 'all';
        const cards = [...this.el.querySelectorAll('.meb_order_card')];
        let visible = 0;
        for (const card of cards) {
            const show = card.dataset.customer.includes(query) && (status === 'all' || card.dataset.status === status);
            card.hidden = !show;
            visible += Number(show);
        }
        const empty = this.el.querySelector('.meb_no_matches');
        if (empty) { empty.hidden = !cards.length || visible > 0; }
    }
}

registry.category('public.interactions').add('meb.carpenter_dashboard', CarpenterDashboard);

export class CarpenterLogin extends Interaction {
    static selector = '.o_meb_carpenter_login form';
    dynamicContent = { _root: { 't-on-submit': this.showProgress } };

    showProgress() {
        const button = this.el.querySelector('[type="submit"]');
        button.disabled = true;
        button.setAttribute('aria-busy', 'true');
        button.textContent = 'Signing in…';
    }
}

registry.category('public.interactions').add('meb.carpenter_login', CarpenterLogin);
