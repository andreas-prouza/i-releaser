/*
 * Events of objects and deployments (docs/features/object-events.md): one table for the dialog of an object
 * (pages/object-dialog.js) and the page Events (pages/events.js). Messages and details come from scripts: only textContent.
 */
import { element } from './dom.js';
import { zone_name } from './time.js';


const LEVEL_ICON = {error: 'bi-x-octagon text-danger', warning: 'bi-exclamation-triangle text-warning', info: 'bi-info-circle text-secondary'};


function dash(value) {
    return value === null || value === undefined || value === '' ? '–' : String(value);
}


/** What happened, as text */
export function describe(event) {

    switch (event.event) {
    case 'added':
        return 'Added to the deployment';
    case 'status_changed':
        return `Status ${dash(event.old_value)} → ${dash(event.new_value)}`;
    case 'ready_changed':
        return event.new_value === 'true' ? 'Included (ready)' : 'Excluded (not ready)';
    case 'level_changed':
        return `Level ${dash(event.old_value)} → ${dash(event.new_value)}`;
    case 'properties_changed':
        return `Properties changed: ${dash(event.message)}`;
    default:
        return event.message || event.event;
    }
}


/** '2026-12-23 14:05:09 CET': with seconds, events follow each other quickly */
function local_time_seconds(iso) {
    const date = new Date(iso);
    if (!iso || Number.isNaN(date.getTime())) {
        return iso;
    }
    const pad = (n) => String(n).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())} ${zone_name(date)}`;
}


function time_cell(value) {
    return element('time', local_time_seconds(value), {datetime: value, title: value});
}


function event_cell(event) {
    const cell = document.createElement('span');
    cell.append(element('i', '', {class: `bi ${LEVEL_ICON[event.level] || LEVEL_ICON.info} me-1`, 'aria-hidden': 'true'}),
                element('span', event.level, {class: 'visually-hidden'}),
                element('code', event.event));
    return cell;
}


function what_cell(event) {
    const cell = document.createElement('span');
    cell.append(document.createTextNode(describe(event)));
    if (event.details && !['properties_changed'].includes(event.event)) {
        const details = element('details', '', {class: 'ir-event-details'});
        details.append(element('summary', 'Details'), element('pre', JSON.stringify(event.details, null, 2), {class: 'ir-mono mb-0'}));
        cell.append(details);
    }
    return cell;
}


function deployment_link(event) {
    return element('a', `${event.project} ${dash(event.version)}`, {href: `/show_details/${encodeURIComponent(event.meta_file_id)}`});
}


/**
 * The rows of a table of events.
 *
 * @param events   Items of the Web API
 * @param columns  Names of the columns: time, deployment, object, stage, event, what, user
 */
export function event_rows(events, columns) {

    return events.map((event) => {
        const tr = document.createElement('tr');
        if (event.in_rollback) {
            tr.className = 'ir-event-rollback';
        }
        for (const column of columns) {
            const td = document.createElement('td');
            if (column === 'time') {
                td.append(time_cell(event.time));
            } else if (column === 'deployment') {
                td.append(deployment_link(event));
            } else if (column === 'object') {
                td.append(event.name ? element('span', `${event.prod_lib}/${event.name} (${event.type})`, {class: 'ir-mono'}) : element('span', 'Deployment', {class: 'ir-reason'}));
            } else if (column === 'stage') {
                td.textContent = [event.stage, event.step].filter(Boolean).join(' · ') || '–';
            } else if (column === 'event') {
                td.append(event_cell(event));
                if (event.in_rollback) {
                    td.append(document.createTextNode(' '), element('span', 'Rollback', {class: 'badge text-bg-warning'}), document.createTextNode(' '), deployment_link(event));
                }
            } else if (column === 'what') {
                td.append(what_cell(event));
            } else if (column === 'user') {
                td.textContent = dash(event.user);
            }
            tr.append(td);
        }
        return tr;
    });
}


const TITLES = {time: 'Time', deployment: 'Deployment', object: 'Object', stage: 'Stage · step', event: 'Event', what: 'What', user: 'User'};


/** An empty table with the head; the rows go into its tBody */
export function events_table(columns) {
    const table = element('table', '', {class: 'table table-sm ir-events-table'});
    const head = document.createElement('tr');
    columns.forEach((column) => head.append(element('th', TITLES[column], {scope: 'col'})));
    table.createTHead().append(head);
    table.append(document.createElement('tbody'));
    return table;
}
