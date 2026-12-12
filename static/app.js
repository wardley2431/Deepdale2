'use strict';

document.querySelectorAll('[data-load-selection]').forEach(button => {
    const input = document.getElementById(button.dataset.source);
    const help = button.nextElementSibling;
    let requestVersion = 0;
    if (help) help.textContent = 'Available fields update when you select a reference. Your other entries are retained.';
    const load = async () => {
        if (!input || !input.value) return;
        const version = ++requestVersion;
        const url = new URL(window.location.href);
        url.searchParams.set(button.dataset.loadSelection, input.value);
        const selector = button.dataset.loadSelection === 'signal'
            ? 'form > .col-lg-4 > .card:first-child .card-body'
            : 'form > .col-lg-7 .card-body';
        button.disabled = true;
        try {
            const response = await fetch(url, {headers: {'X-Requested-With': 'XMLHttpRequest'}});
            if (!response.ok) throw new Error('Could not load the selected measurement fields.');
            const content = new DOMParser().parseFromString(await response.text(), 'text/html');
            if (version !== requestVersion) return;
            const incoming = content.querySelector(selector);
            const current = document.querySelector(selector);
            if (!incoming || !current) throw new Error('Could not load the selected measurement fields.');
            current.replaceChildren(...incoming.childNodes);
            window.history.replaceState(null, '', url);
            if (help) help.textContent = 'Available measurement fields updated. Your other entries have been retained.';
        } catch (error) {
            if (help && version === requestVersion) help.textContent = error.message + ' Try the Load button again.';
        } finally {
            if (version === requestVersion) button.disabled = false;
        }
    };
    button.addEventListener('click', load);
    input?.addEventListener('change', load);
});

const addTrainee = document.querySelector('[data-add-trainee]');
if (addTrainee) {
    addTrainee.addEventListener('click', () => {
        const total = document.getElementById('id_trainees-TOTAL_FORMS');
        const count = Number(total.value);
        if (count >= 100) return;
        const template = document.getElementById('trainee-empty-row');
        const tbody = document.querySelector('[data-trainee-rows]');
        const container = document.createElement('tbody');
        container.innerHTML = template.innerHTML.replaceAll('__prefix__', String(count));
        tbody.appendChild(container.firstElementChild);
        total.value = count + 1;
    });
}

function previewEvidence(input) {
    const preview = document.querySelector(`[data-evidence-preview="${input.dataset.evidenceInput}"]`);
    if (!preview || !input.files.length) return;
    if (preview.dataset.objectUrl) URL.revokeObjectURL(preview.dataset.objectUrl);
    const url = URL.createObjectURL(input.files[0]);
    preview.dataset.objectUrl = url;
    preview.src = url;
    preview.hidden = false;
    const zone = document.querySelector(`[data-paste-zone="${input.dataset.evidenceInput}"]`);
    zone?.classList.add('has-preview');
    const remove = document.getElementById(`id_remove_evidence_${input.dataset.evidenceInput}`);
    if (remove) remove.checked = false;
}

document.querySelectorAll('[data-evidence-input]').forEach(input => input.addEventListener('change', () => previewEvidence(input)));
document.querySelectorAll('[data-paste-zone]').forEach(zone => {
    zone.addEventListener('paste', event => {
        const image = Array.from(event.clipboardData?.items || []).find(item => ['image/png', 'image/jpeg'].includes(item.type));
        if (!image) return;
        const input = document.querySelector(`[data-evidence-input="${zone.dataset.pasteZone}"]`);
        const file = image.getAsFile();
        if (!input || !file) return;
        event.preventDefault();
        const transfer = new DataTransfer();
        transfer.items.add(file);
        input.files = transfer.files;
        previewEvidence(input);
    });
});
