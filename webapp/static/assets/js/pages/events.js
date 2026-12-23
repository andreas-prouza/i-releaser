/*
 * The page Events (templates/overview/list-events.html, docs/features/object-events.md)
 *
 * The filters are the parameters of the URL, so a link (e.g. "In all deployments" of the dialog of an object) opens the
 * page filtered. The rows come page by page from GET /api/v2/object-events (`Show more` with its cursor).
 */
import { get_json } from '../app/api.js';
import { show_error } from '../app/dialogs.js';
import { element } from '../app/dom.js';
import { event_rows, events_table } from '../app/object-events.js';
import { local_input_to_iso, to_local_input } from '../app/time.js';


const COLUMNS = ['time', 'deployment', 'object', 'stage', 'event', 'what', 'user'];
const PAGE_SIZE = 100;

// Parameters of the URL which have no field of the form: kept while they are in the URL
const HIDDEN = ['deployment', 'attribute'];

const form = document.getElementById('events-filter');
const list = document.getElementById('events-list');
const intermediate = document.getElementById('events-intermediate');

// Answers of an older filter are ignored
let generation = 0;


function params_from_url() {
    return new URLSearchParams(location.search);
}


function fill_form(params) {

    for (const field of form.querySelectorAll('[name]')) {
        field.value = params.get(field.name) || '';
    }
    for (const field of form.querySelectorAll('[data-param]')) {
        const value = params.get(field.dataset.param);
        const date = value ? new Date(value) : null;
        field.value = date && !Number.isNaN(date.getTime()) ? to_local_input(date) : '';
    }
    intermediate.checked = params.get('intermediate') === 'true';

    const deployment = document.getElementById('events-deployment');
    deployment.hidden = !params.get('deployment');
    deployment.textContent = params.get('deployment') ? `Only the events of deployment ${params.get('deployment')}. Clear removes this filter.` : '';
}


function params_from_form(previous) {

    const params = new URLSearchParams();
    for (const field of form.querySelectorAll('[name]')) {
        if (field.value.trim() !== '') {
            params.set(field.name, field.value.trim());
        }
    }
    for (const field of form.querySelectorAll('[data-param]')) {
        const iso = local_input_to_iso(field.value);
        if (iso) {
            params.set(field.dataset.param, iso);
        }
    }
    if (intermediate.checked) {
        params.set('intermediate', 'true');
    }
    for (const key of HIDDEN) {
        if (previous.get(key)) {
            params.set(key, previous.get(key));
        }
    }
    return params;
}


function api_params(params, cursor) {
    const result = new URLSearchParams(params);
    result.set('intermediate', params.get('intermediate') === 'true' ? 'true' : 'false');
    result.set('limit', String(PAGE_SIZE));
    if (cursor) {
        result.set('cursor', cursor);
    }
    return result;
}


async function load(params, cursor = null) {

    const mine = cursor ? generation : ++generation;
    let page;
    try {
        page = await get_json(`/api/v2/object-events?${api_params(params, cursor)}`);
    } catch (error) {
        if (mine === generation) {
            list.replaceChildren(element('p', error.message, {class: 'ir-reason mb-0'}));
            if (error.status !== 401 && error.status !== 422) {
                show_error(error);
            }
        }
        return;
    }
    if (mine !== generation) {
        return;
    }

    let table = list.querySelector('table');
    if (!cursor) {
        if (page.items.length === 0) {
            list.replaceChildren(element('p', 'No events for this filter', {class: 'ir-reason mb-0'}));
            return;
        }
        table = events_table(COLUMNS);
        const wrapper = element('div', '', {class: 'table-responsive'});
        wrapper.append(table);
        list.replaceChildren(wrapper);
    }
    table.tBodies[0].append(...event_rows(page.items, COLUMNS));

    list.querySelector('.ir-events-more')?.remove();
    if (page.next_cursor) {
        const more = element('button', 'Show more', {type: 'button', class: 'btn btn-sm btn-outline-secondary ir-events-more'});
        more.addEventListener('click', () => load(params, page.next_cursor));
        list.append(more);
    }
}


function apply(params) {
    const csv_params = new URLSearchParams(params);
    csv_params.set('intermediate', params.get('intermediate') === 'true' ? 'true' : 'false');
    document.getElementById('events-csv').href = `/events.csv?${csv_params}`;
    list.replaceChildren(element('p', 'Loading …', {class: 'ir-reason mb-0'}));
    load(params);
}


form.addEventListener('submit', (event) => {
    event.preventDefault();
    const params = params_from_form(params_from_url());
    history.pushState(null, '', `${location.pathname}${params.size ? '?' + params : ''}`);
    fill_form(params);
    apply(params);
});

document.getElementById('events-clear').addEventListener('click', () => {
    history.pushState(null, '', location.pathname);
    const params = new URLSearchParams();
    fill_form(params);
    apply(params);
});

window.addEventListener('popstate', () => {
    const params = params_from_url();
    fill_form(params);
    apply(params);
});


const start = params_from_url();
fill_form(start);
apply(start);
