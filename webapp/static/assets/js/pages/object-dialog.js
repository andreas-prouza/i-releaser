/*
 * The dialog of an object of the deployment page (docs/features/object-details-in-web-app.md,
 * docs/features/object-properties-in-web-app.md): details, the library in each stage, properties, source (and its
 * changes since the previous deployment), the steps which name the object, its events (docs/features/object-events.md).
 * Edit: level and properties.
 *
 * Details and properties come from the row of the objects table, the rest from GET /api/v2/deployments/{id}/objects/{object_id}
 * and .../events.
 * All values are set with textContent.
 */
import { get_json, patch_json } from '../app/api.js';
import { confirm_action, show_error, toast } from '../app/dialogs.js';
import { element } from '../app/dom.js';
import { event_rows, events_table } from '../app/object-events.js';


// Set by the DB deployment: shown, never edited (modules/db_deployment/objects.py C_PROPERTY)
const DB_DEPLOYMENT = 'db_deployment';

const MAX_LEVEL = 999;

// The object the dialog shows: a late answer for another object is ignored
let current = null;


function dash(value) {
    return value === null || value === undefined || value === '' ? '–' : String(value);
}


function editable_properties(row) {
    const {[DB_DEPLOYMENT]: _, ...rest} = row.properties || {};
    return rest;
}


function dialog_element() {
    return document.getElementById('object-dialog');
}


/** Closes the Bootstrap dialog: another dialog (SweetAlert2, the log) can't be opened over it, its focus trap would take the focus */
function wait_until_hidden(modal_element) {
    return new Promise((resolve) => {
        if (!modal_element.classList.contains('show')) {
            resolve();
            return;
        }
        modal_element.addEventListener('hidden.bs.modal', () => resolve(), {once: true});
        bootstrap.Modal.getOrCreateInstance(modal_element).hide();
    });
}


function object_url(meta_file_id, row) {
    return `/api/v2/deployments/${meta_file_id}/objects/${row.id}`;
}



//------------------------------------------------------------------------------
// Edit: level and properties
//------------------------------------------------------------------------------

async function edit_object(meta_file_id, row, options) {

    await wait_until_hidden(dialog_element());

    const before_text = JSON.stringify(editable_properties(row), null, 2);

    const form = document.createElement('div');
    form.className = 'text-start';

    const level = element('input', '', {id: 'object-level-input', type: 'number', min: '0', max: String(MAX_LEVEL), step: '1', class: 'form-control'});
    level.value = String(row.level ?? 0);
    form.append(element('label', 'Level', {for: 'object-level-input', class: 'form-label fw-semibold'}), level);
    form.append(element('p', 'The order of the deployment: objects of a lower level are deployed first.', {class: 'ir-reason small mt-1'}));

    const input = element('textarea', '', {id: 'object-properties-input', class: 'form-control font-monospace', rows: '12', spellcheck: 'false'});
    input.value = before_text;
    form.append(element('label', 'Properties (JSON object)', {for: 'object-properties-input', class: 'form-label fw-semibold'}), input);
    form.append(element('p', 'Properties can go into the commands of the steps (e.g. SET_LIBL). A change voids an approval of the four-eyes check.', {class: 'ir-reason small mt-2 mb-0'}));
    if (row.properties && DB_DEPLOYMENT in row.properties) {
        form.append(element('p', `${DB_DEPLOYMENT}: ${JSON.stringify(row.properties[DB_DEPLOYMENT])} is set by the DB deployment and stays as it is.`, {class: 'ir-reason small mb-0'}));
    }

    const result = await confirm_action({
        title: `Edit ${row.name}.${row.type}`,
        confirm: 'Save',
        icon: null,
        html: form,
        action: async () => {
            const new_level = Number(level.value);
            if (level.value.trim() === '' || !Number.isInteger(new_level) || new_level < 0 || new_level > MAX_LEVEL) {
                throw new Error(`The level has to be a number from 0 to ${MAX_LEVEL}`);
            }
            let properties;
            try {
                properties = JSON.parse(input.value.trim() || '{}');
            } catch (error) {
                throw new Error(`Not valid JSON: ${error.message}`);
            }
            if (properties === null || typeof properties !== 'object' || Array.isArray(properties)) {
                throw new Error('The properties need to be a JSON object: {"name": "value", ...}');
            }

            const change = {};
            if (new_level !== row.level) {
                change.level = new_level;
            }
            if (JSON.stringify(properties, null, 2) !== before_text) {
                change.properties = properties;
            }
            if (Object.keys(change).length === 0) {
                return 'unchanged';
            }
            const saved = await patch_json(object_url(meta_file_id, row), change);
            row.level = saved.level;
            row.properties = saved.properties;
            return 'saved';
        },
    });

    if (result === 'saved') {
        toast('Object saved');
        options.on_saved?.();
    }
    // Back to the object, except after Cancel
    if (result !== null) {
        show_object(meta_file_id, row, options);
    }
}



//------------------------------------------------------------------------------
// Parts of the dialog
//------------------------------------------------------------------------------

function show_details(row) {

    const details = document.getElementById('object-dialog-details');
    details.replaceChildren();
    for (const [label, value] of [
        ['Production library', row.prod_lib],
        ['Source library', row.lib],
        ['Level', row.level],
        ['Source', row.source],
        ['Source only', row.source_only],
        ['Status', row.status],
    ]) {
        details.append(element('dt', label), element('dd', dash(value), {class: 'ir-mono'}));
    }
}


function show_properties(row) {

    const has_properties = Object.keys(row.properties || {}).length > 0;
    const code = document.querySelector('#object-dialog-properties code');
    code.textContent = JSON.stringify(row.properties || {}, null, 2);
    if (has_properties && window.Prism) {
        Prism.highlightElement(code);
    }
    document.getElementById('object-dialog-properties').hidden = !has_properties;
    document.getElementById('object-dialog-no-properties').hidden = has_properties;
}


function table(headers, rows) {
    const node = element('table', '', {class: 'table table-sm ir-object-table'});
    const head = document.createElement('tr');
    headers.forEach((header) => head.append(element('th', header)));
    node.append(element('thead'));
    node.tHead.append(head);
    const body = document.createElement('tbody');
    rows.forEach((cells) => {
        const tr = document.createElement('tr');
        cells.forEach((cell) => {
            const td = document.createElement('td');
            td.append(cell instanceof Node ? cell : document.createTextNode(dash(cell)));
            tr.append(td);
        });
        body.append(tr);
    });
    node.append(body);
    return node;
}


function show_targets(details) {

    const box = document.getElementById('object-dialog-targets');
    if (details.targets.length === 0) {
        box.replaceChildren(element('p', 'No stage of this deployment has steps', {class: 'ir-reason mb-0'}));
        return;
    }
    box.replaceChildren(table(['Stage', 'Library'], details.targets.map((target) => [
        target.stage,
        element('span', target.library + (target.mapped ? '  (mapped, lib_mapping of the stage)' : ''), {class: 'ir-mono'}),
    ])));
}


function show_steps(meta_file_id, details, options) {

    const box = document.getElementById('object-dialog-steps');
    if (details.steps.length === 0) {
        box.replaceChildren(element('p', 'No step names this object (yet): steps are found by the name of the object in their command', {class: 'ir-reason mb-0'}));
        return;
    }

    const rows = details.steps.map((step) => {
        const logs = document.createElement('span');
        const run = step.last_run;
        for (const [type, label, has] of [['output', 'Log', run?.has_output], ['errors', 'Errors', run?.has_errors]]) {
            if (!has) {
                continue;
            }
            const button = element('button', label, {type: 'button', class: `btn btn-sm btn-outline-${type === 'errors' ? 'danger' : 'secondary'} me-1`});
            button.addEventListener('click', async () => {
                await wait_until_hidden(dialog_element());
                options.show_log({runId: String(run.id), logType: type, title: `${step.stage} · ${step.step} · ${run.time || ''}`});
            });
            logs.append(button);
        }
        return [step.stage, `${step.sequence} ${step.step}`, step.status, element('code', step.cmd), logs];
    });

    const parts = [table(['Stage', 'Step', 'Status', 'Command', ''], rows)];
    if (details.steps_total > details.steps.length) {
        parts.push(element('p', `The first ${details.steps.length} of ${details.steps_total} steps`, {class: 'ir-reason mb-0'}));
    }
    box.replaceChildren(...parts);
}


function source_note(text) {
    document.getElementById('object-dialog-source-note').textContent = text;
}


/** A unified diff, one element per line: added, removed and the header of a part with their own colour */
function show_diff(pre, diff) {
    pre.replaceChildren(...diff.split('\n').map((line) => {
        const kind = line.startsWith('@@') ? 'd-hunk' : line.startsWith('+') && !line.startsWith('+++') ? 'd-add' : line.startsWith('-') && !line.startsWith('---') ? 'd-del' : null;
        return kind ? element('span', line, {class: kind}) : document.createTextNode(line + '\n');
    }));
}


async function load_source(meta_file_id, row, compare) {

    const pre = document.getElementById('object-dialog-source');
    const object = current;
    let data;
    try {
        data = await get_json(`${object_url(meta_file_id, row)}/source${compare ? '?compare=true' : ''}`);
    } catch (error) {
        if (error.status !== 401) {
            show_error(error);
        }
        return;
    }
    if (object !== current) {
        return;
    }

    pre.hidden = true;
    if (data.binary) {
        source_note('The source is a binary file');
        return;
    }

    if (!compare) {
        pre.textContent = data.text;
        pre.hidden = false;
        source_note(data.truncated ? `Only the first 512 KB of ${data.size} bytes` : '');
        return;
    }

    const previous = data.previous;
    if (!previous) {
        source_note('The object has not been deployed before');
    } else if (!previous.found) {
        source_note(`The deployment of version ${previous.version} has no copy of the source any more (removed by the retention, or not copied)`);
    } else if (previous.diff === null) {
        source_note(`The source of version ${previous.version} can't be compared (binary)`);
    } else if (previous.diff === '') {
        source_note(`No changes since version ${previous.version}`);
    } else {
        show_diff(pre, previous.diff);
        pre.hidden = false;
        source_note(`Changes since version ${previous.version}` + (previous.truncated ? ' (only the first 512 KB)' : ''));
    }
}


function show_source(meta_file_id, row, details) {

    const buttons = document.getElementById('object-dialog-source-buttons');
    const compare = document.getElementById('object-dialog-compare');

    if (!row.source) {
        source_note('The object has no source in the object list');
        return;
    }
    if (!details.has_source) {
        source_note(`The deployment has no copy of the source ${row.source} (copied by the step which loads the objects, e.g. scripts/obi.py)`);
        return;
    }

    source_note('');
    buttons.hidden = false;
    document.getElementById('object-dialog-show-source').onclick = () => load_source(meta_file_id, row, false);
    compare.hidden = details.previous === null;
    if (details.previous) {
        compare.querySelector('span').textContent = `Compare with version ${details.previous.version ?? details.previous.meta_file_id}`;
        compare.onclick = () => load_source(meta_file_id, row, true);
    }
}


//------------------------------------------------------------------------------
// Events: the timeline of the object (docs/features/object-events.md)
//------------------------------------------------------------------------------

const EVENT_COLUMNS = ['time', 'stage', 'event', 'what', 'user'];
const EVENT_PAGE = 50;


function rollback_note(timeline) {
    const links = timeline.rollbacks.map((rollback) =>
        element('a', `${rollback.project} ${rollback.version ?? rollback.id} (${rollback.status})`, {href: `/show_details/${encodeURIComponent(rollback.id)}`}));
    if (links.length === 0) {
        return null;
    }
    const note = element('p', 'Rolled back by ', {class: 'ir-reason mb-2'});
    links.forEach((link, index) => note.append(...(index > 0 ? [document.createTextNode(', '), link] : [link])));
    note.append(document.createTextNode('. Its events of this object are marked.'));
    return note;
}


async function load_events(meta_file_id, row, cursor = null) {

    const object = current;
    const box = document.getElementById('object-dialog-events');
    const intermediate = document.getElementById('object-dialog-intermediate').checked;
    const params = new URLSearchParams({intermediate: String(intermediate), limit: String(EVENT_PAGE)});
    if (cursor) {
        params.set('cursor', cursor);
    }

    let timeline;
    try {
        timeline = await get_json(`${object_url(meta_file_id, row)}/events?${params}`);
    } catch (error) {
        if (object === current && error.status !== 401) {
            box.replaceChildren(element('p', error.message, {class: 'ir-reason mb-0'}));
        }
        return;
    }
    if (object !== current) {
        return;
    }

    let table = box.querySelector('table');
    if (!cursor) {
        if (timeline.items.length === 0) {
            box.replaceChildren(element('p', 'No events (yet)', {class: 'ir-reason mb-0'}));
            return;
        }
        table = events_table(EVENT_COLUMNS);
        box.replaceChildren(...[rollback_note(timeline), table].filter(Boolean));
    }
    table.tBodies[0].append(...event_rows(timeline.items, EVENT_COLUMNS));

    box.querySelector('.ir-events-more')?.remove();
    if (timeline.next_cursor) {
        const more = element('button', 'Show more', {type: 'button', class: 'btn btn-sm btn-outline-secondary ir-events-more'});
        more.addEventListener('click', () => load_events(meta_file_id, row, timeline.next_cursor));
        box.append(more);
    }
}


function show_events(meta_file_id, row) {

    const all = document.getElementById('object-dialog-all-events');
    all.href = `/events?${new URLSearchParams({prod_lib: row.prod_lib, name: row.name, type: row.type, attribute: row.attribute})}`;

    const intermediate = document.getElementById('object-dialog-intermediate');
    intermediate.onchange = () => load_events(meta_file_id, row);
    load_events(meta_file_id, row);
}



function reset_loaded_parts() {
    const loading = () => element('p', 'Loading …', {class: 'ir-reason mb-0'});
    document.getElementById('object-dialog-targets').replaceChildren(loading());
    document.getElementById('object-dialog-steps').replaceChildren(loading());
    document.getElementById('object-dialog-events').replaceChildren(loading());
    document.getElementById('object-dialog-source-buttons').hidden = true;
    document.getElementById('object-dialog-compare').hidden = true;
    const pre = document.getElementById('object-dialog-source');
    pre.hidden = true;
    pre.replaceChildren();
    source_note('');
}


async function load_details(meta_file_id, row, options) {

    const object = current;
    let details;
    try {
        details = await get_json(object_url(meta_file_id, row));
    } catch (error) {
        if (object === current && error.status !== 401) {
            const failed = () => element('p', error.message, {class: 'ir-reason mb-0'});
            document.getElementById('object-dialog-targets').replaceChildren(failed());
            document.getElementById('object-dialog-steps').replaceChildren(failed());
        }
        return;
    }
    if (object !== current) {
        return;
    }
    show_targets(details);
    show_source(meta_file_id, row, details);
    show_steps(meta_file_id, details, options);
}



/**
 * Opens the dialog of an object.
 *
 * @param row       The row of the objects table (GET /api/deployment_objects/{id})
 * @param options   on_saved: after a change (refresh of the table); show_log({runId, logType, title}): the log dialog of the page
 */
export function show_object(meta_file_id, row, options = {}) {

    current = {};
    document.getElementById('object-dialog-title').textContent = `${row.name}.${row.type} (${row.attribute})`;

    show_details(row);
    show_properties(row);
    reset_loaded_parts();

    // Disabled with the reason (permission, finished), as the other actions of the page. The server checks it again.
    const edit = document.getElementById('object-dialog-edit');
    const reason = row.edit_reason || '';
    edit.disabled = reason !== '';
    edit.title = reason;
    document.getElementById('object-dialog-edit-reason').textContent = reason;
    edit.onclick = () => edit_object(meta_file_id, row, options);

    bootstrap.Modal.getOrCreateInstance(dialog_element()).show();
    load_details(meta_file_id, row, options);
    show_events(meta_file_id, row);
}
