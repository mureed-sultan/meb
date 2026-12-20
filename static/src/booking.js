import { Interaction } from '@web/public/interaction';
import { registry } from '@web/core/registry';
import { _t } from '@web/core/l10n/translation';
import { MebBookingGrid } from './cutting_grid';

export class BookingForm extends Interaction {
    static selector = '.o_meb_booking_form';
    dynamicContent = {
        _root: { 't-on-submit.prevent': this.onSubmit, 't-on-keydown': this.onKeydown },
        '[name="size_unit"]': { 't-on-change': this.onUnitChange },
        '[name="attachments"]': { 't-on-change': this.onFiles },
        _window: { 't-on-beforeunload': this.onLeave },
    };
    setup() {
        this.options = JSON.parse(this.el.dataset.options);
        this.api = {};
        this.rowCount = 0;
        this.busy = false;
        this.submitted = false;
        this.previewUrls = [];
        this.fileError = '';
        this.el.querySelector('.meb_grid_mount').replaceChildren();
        this.mountComponent(this.el.querySelector('.meb_grid_mount'), MebBookingGrid, {
            options: this.options, api: this.api, onChange: count => { this.rowCount = count; },
        });
    }
    onUnitChange(event) { this.api.setUnit(event.target.value); }
    onKeydown(event) {
        if (event.defaultPrevented || event.isComposing) { return; }
        if (event.ctrlKey && event.key === 'Enter') {
            event.preventDefault();
            this.el.requestSubmit();
        } else if (event.altKey && event.key.toLowerCase() === 'n') {
            event.preventDefault();
            this.api.focusEntry();
        } else if (event.key === 'Enter' && event.target.matches('input:not([list]):not([type="checkbox"]):not([type="file"]):not([type="submit"])')) {
            event.preventDefault();
            const fields = [...this.el.querySelectorAll('input, select, textarea, button')]
                .filter(el => !el.disabled && el.type !== 'hidden' && el.tabIndex >= 0 && el.getClientRects().length);
            fields[fields.indexOf(event.target) + 1]?.focus();
        }
    }
    onLeave(event) {
        if (this.rowCount && !this.submitted) { event.preventDefault(); event.returnValue = ''; }
    }
    showError(message) {
        const el = this.el.querySelector('.meb_form_error');
        el.textContent = message;
        el.hidden = !message;
        if (message) { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
    }
    onFiles(event) {
        this.previewUrls.forEach(url => URL.revokeObjectURL(url));
        this.previewUrls = [];
        const target = this.el.querySelector('.meb_previews');
        target.replaceChildren();
        this.fileError = '';
        const files = [...event.target.files];
        if (files.length > 5 || files.some(f => f.size > this.options.maxUpload * 1024 * 1024) ||
            files.reduce((sum, f) => sum + f.size, 0) > this.options.maxUpload * 3 * 1024 * 1024 ||
            files.some(f => !['image/jpeg', 'image/png', 'image/webp', 'application/pdf'].includes(f.type))) {
            this.fileError = _t('Choose up to five JPEG, PNG, WebP or PDF files within the upload limits.');
            event.target.value = '';
            this.showError(this.fileError);
            return;
        }
        for (const file of files) {
            const box = document.createElement('div');
            box.className = 'meb_preview';
            if (file.type.startsWith('image/')) {
                const img = document.createElement('img');
                img.src = URL.createObjectURL(file);
                this.previewUrls.push(img.src);
                img.alt = file.name;
                box.append(img);
            }
            const label = document.createElement('span');
            label.textContent = file.name;
            box.append(label);
            target.append(box);
        }
        this.showError('');
    }
    async onSubmit() {
        if (this.busy || this.submitted) { return; }
        const button = this.el.querySelector('.meb_submit');
        try {
            if (!this.el.reportValidity()) { return; }
            this.api.validate();
            if (this.fileError) { throw new Error(this.fileError); }
            this.busy = true;
            button.disabled = true;
            button.textContent = _t('Submitting…');
            this.el.querySelector('.meb_submit_status').hidden = false;
            this.showError('');
            const data = new FormData(this.el);
            data.set('lines', JSON.stringify(this.api.serialize()));
            const result = await this.waitFor(this.services.http.post(this.el.action, data));
            if (result.error) {
                const match = result.error.match(/Row (\d+)/);
                if (match) { this.api.markError(Number(match[1])); }
                throw new Error(result.error);
            }
            this.submitted = true;
            this.el.querySelector('.meb_fields').hidden = true;
            const panel = this.el.querySelector('.meb_success');
            panel.querySelector('.meb_booking_number').textContent = result.name;
            panel.querySelector('.meb_view_link').href = result.url;
            panel.hidden = false;
            panel.scrollIntoView({ block: 'center' });
        } catch (error) { this.showError(error.message || _t('Submission failed. Please retry.')); }
        finally {
            this.busy = false;
            button.disabled = false;
            button.textContent = _t('Submit Booking');
            this.el.querySelector('.meb_submit_status').hidden = true;
        }
    }
    destroy() { this.previewUrls.forEach(url => URL.revokeObjectURL(url)); }
}
registry.category('public.interactions').add('meb.booking_form', BookingForm);
