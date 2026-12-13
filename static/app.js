'use strict';

const taskComments = document.querySelector('[data-task-comments]');
function updateCommentCount() {
    const summary = taskComments?.querySelector('[data-comment-summary]');
    if (!summary) return;
    const checked = [...taskComments.querySelectorAll('input[name="selected_fields"]:checked')];
    const blanks = checked.filter(box => box.closest('label').querySelector('.comment-blank'));
    summary.textContent = checked.length + ' selected · ' + blanks.length + ' with blank references';
}

if (taskComments) {
    // The panel remains mounted when the signal changes, but its children are replaced.
    taskComments.addEventListener('click', event => {
        const action = event.target.closest('[data-select-comments]');
        if (!action) return;
        const includeAll = action.dataset.selectComments === 'all';
        for (const group of taskComments.querySelectorAll('[data-comment-group]')) {
            const kind = group.dataset.commentGroup;
            if (kind === 'inactive') continue;
            for (const box of group.querySelectorAll('input[name="selected_fields"]')) {
                box.checked = includeAll || kind !== 'extra';
            }
        }
        const others = taskComments.querySelector('[data-other-comments]');
        if (others) others.open = includeAll;
        updateCommentCount();
    });
    taskComments.addEventListener('change', updateCommentCount);
    updateCommentCount();
}

document.querySelectorAll('[data-load-selection]').forEach(button => {
    const input = document.getElementById(button.dataset.source);
    const help = button.nextElementSibling;
    const isTask = button.dataset.loadSelection === 'signal';
    const save = isTask ? button.form.querySelector('[data-save-task]') : null;
    const selector = isTask ? '[data-task-comments]' : 'form > .col-lg-7 .card-body';
    const errorMessage = isTask ? 'Could not load comments for this Signal File.' : 'Could not load the selected measurement fields.';
    let requestVersion = 0;
    if (help && !isTask) help.textContent = 'Available fields update when you select a reference. Your other entries are retained.';
    const load = async () => {
        const version = ++requestVersion;
        const url = new URL(window.location.href);
        if (!input?.value) {
            if (isTask) {
                taskComments.textContent = 'Select a Signal File to load its comments.';
                url.searchParams.delete('signal');
                window.history.replaceState(null, '', url);
                save.disabled = true;
                help.textContent = '';
            }
            button.disabled = false;
            return;
        }
        url.searchParams.set(button.dataset.loadSelection, input.value);
        button.disabled = true;
        if (isTask) {
            save.disabled = true;
            taskComments.textContent = 'Loading comments…';
        }
        try {
            const response = await fetch(url, {headers: {'X-Requested-With': 'XMLHttpRequest'}});
            if (!response.ok) throw new Error(errorMessage);
            const content = new DOMParser().parseFromString(await response.text(), 'text/html');
            if (version !== requestVersion) return;
            const incoming = content.querySelector(selector);
            const current = document.querySelector(selector);
            if (!incoming || !current) throw new Error(errorMessage);
            if (isTask && incoming.querySelector('[name="loaded_signal"]')?.value !== input.value) {
                throw new Error(errorMessage);
            }
            current.replaceChildren(...incoming.childNodes);
            window.history.replaceState(null, '', url);
            if (isTask) {
                updateCommentCount();
                save.disabled = false;
                help.textContent = 'Comments loaded. Review the selected fields before saving.';
            } else if (help) {
                help.textContent = 'Available measurement fields updated. Your other entries have been retained.';
            }
        } catch (error) {
            if (version !== requestVersion) return;
            if (isTask) taskComments.textContent = errorMessage;
            if (help) help.textContent = errorMessage + ' Try the ' + button.textContent.trim() + ' button again.';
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
