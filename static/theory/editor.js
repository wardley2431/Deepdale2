'use strict';

const questionKind = document.getElementById('id_kind');
if (questionKind) {
    const applicability = {
        choices_text: ['single', 'multiple'],
        boolean_answer: ['boolean'],
        expected_number: ['number'],
        tolerance: ['number'],
        accepted_text: ['text'],
        case_sensitive: ['text'],
    };
    const updateAnswerRule = () => {
        for (const [name, kinds] of Object.entries(applicability)) {
            const input = document.getElementById(`id_${name}`);
            const visible = kinds.includes(questionKind.value);
            const row = input?.closest('.mb-3');
            if (row) row.hidden = !visible;
            if (input) input.disabled = !visible;
        }
    };
    questionKind.addEventListener('change', updateAnswerRule);
    updateAnswerRule();
}

document.querySelector('[data-add-theory-question]')?.addEventListener('click', () => {
    const total = document.getElementById('id_questions-TOTAL_FORMS');
    const index = Number(total.value);
    if (index >= 100) return;
    const holder = document.createElement('tbody');
    holder.innerHTML = document.getElementById('theory-empty-question-row').innerHTML.replaceAll('__prefix__', String(index));
    const row = holder.firstElementChild;
    row.querySelector(`[name="questions-${index}-position"]`).value = index + 1;
    document.querySelector('[data-theory-question-rows]').appendChild(row);
    total.value = index + 1;
});
