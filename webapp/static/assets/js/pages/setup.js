/*
 * Administration, part Setup (templates/admin/setup.html, docs/features/setup-page.md)
 *
 * - Run checks: the server checks directories, scripts and target systems; the rows of the table are replaced.
 * - Workflow from a template: the fields of the template, a preview made by the server, then `Create workflow`.
 *   The server builds the workflow again from the values: the JSON of the preview isn't sent.
 * - Test deployment: opens the page of the new deployment.
 */
import { post_json } from '../app/api.js';
import { reload_with_toast, show_error } from '../app/dialogs.js';
import { element, on_action, read_json } from '../app/dom.js';


const KINDS = {directory: 'Directory', script: 'Script', host: 'Target system'};

const templates = read_json('workflow-templates') || [];
const form = document.getElementById('workflow-form');
const select = document.getElementById('workflow-template');
const fields = document.getElementById('workflow-fields');
const preview = document.getElementById('workflow-preview');
const warnings = document.getElementById('workflow-warnings');
const error_box = document.getElementById('workflow-error');

// Template and values of the preview which is shown: `Create workflow` sends them
let previewed = null;


/* Checks */

function pill(view) {
    const node = element('span', '', {class: `ir-pill k-${view.kind}`});
    node.append(element('i', '', {class: `bi bi-${view.icon}`, 'aria-hidden': 'true'}), view.text);
    return node;
}


function check_row(check) {
    const row = element('tr', '', {'data-check': check.kind, 'data-status': check.status});
    const status = element('td');
    status.append(pill(check.status_view));
    row.append(status, element('td', KINDS[check.kind]), element('td', check.name, {class: 'ir-mono'}),
        element('td', check.used_by), element('td', check.text || '–'));
    return row;
}


on_action('run-setup-checks', async (button) => {

    const label = button.querySelector('span');
    button.disabled = true;
    label.textContent = 'Checking …';

    try {
        const data = await post_json('/api/setup/checks');
        document.getElementById('setup-checks').replaceChildren(...data.checks.map(check_row));
    } catch (error) {
        if (error.status !== 401) {
            show_error(error, 'Not checked');
        }
    } finally {
        button.disabled = false;
        label.textContent = 'Run checks';
    }
});


/* Workflow from a template */

function hide_preview() {
    previewed = null;
    preview.hidden = true;
    error_box.hidden = true;
}


function show_fields() {
    const template = templates.find((t) => t.name === select.value);
    document.getElementById('workflow-stages').textContent = template?.stages || '';
    fields.replaceChildren(...(template?.fields || []).map((field) => {
        const id = `workflow-field-${field.name}`;
        const group = element('div');
        const input = element('input', '', {id, type: 'text', class: 'form-control form-control-sm', name: field.name, required: '', spellcheck: 'false',
            autocapitalize: 'none', placeholder: `e.g. ${field.sample}`});
        input.value = field.value;
        group.append(element('label', field.label, {for: id, class: 'form-label'}), input);
        return group;
    }));
    hide_preview();
}


select?.addEventListener('change', show_fields);
// The preview has to be what is created
fields?.addEventListener('input', hide_preview);

form?.addEventListener('submit', async (event) => {

    event.preventDefault();
    hide_preview();

    const request = {template: select.value, values: Object.fromEntries([...fields.querySelectorAll('input')].map((input) => [input.name, input.value.trim()]))};

    try {
        const data = await post_json('/api/setup/workflow/preview', request);
        preview.querySelector('code').textContent = JSON.stringify(data.workflow, null, 2);
        warnings.replaceChildren(...data.warnings.map((text) => element('div', text)));
        warnings.hidden = data.warnings.length === 0;
        preview.hidden = false;
        previewed = request;
    } catch (error) {
        if (error.status !== 401) {
            error_box.textContent = error.message;
            error_box.hidden = false;
        }
    }
});


on_action('create-workflow', async (button) => {

    if (previewed === null) {
        return;
    }

    button.disabled = true;
    try {
        const data = await post_json('/api/setup/workflow', previewed);
        reload_with_toast(`Workflow ${data.name} created`);
    } catch (error) {
        button.disabled = false;
        if (error.status !== 401) {
            show_error(error, 'Not created');
        }
    }
});


/* Test deployment */

on_action('start-test-deployment', async (button) => {

    button.disabled = true;
    try {
        const data = await post_json('/api/setup/test_deployment');
        location.href = `/show_details/${encodeURIComponent(data.meta_file_id)}`;
    } catch (error) {
        button.disabled = false;
        if (error.status !== 401) {
            show_error(error, 'Not started');
        }
    }
});


if (select) {
    show_fields();
}
