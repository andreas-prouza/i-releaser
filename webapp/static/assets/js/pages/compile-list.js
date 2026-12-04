/*
 * The compile list of the deployment page (docs/features/object-details-in-web-app.md#compile-list): loaded when it's
 * opened, page by page (it can have up to C_MAX_COMPILE_LIST_SIZE), from GET /api/v2/deployments/{id}/compile-list.
 * Its values come from the user who created the deployment: only textContent.
 */
import { get_json } from '../app/api.js';
import { show_error } from '../app/dialogs.js';
import { element } from '../app/dom.js';


const PAGE_SIZE = 50;
const SEARCH_DELAY_MS = 300;


function dash(value) {
    return value === null || value === undefined || value === '' ? '–' : String(value);
}


function row_element(row) {

    const tr = document.createElement('tr');
    tr.append(element('td', dash(row.level)));

    const source = document.createElement('td');
    source.append(row.raw !== null && row.raw !== undefined ? element('code', row.raw) : element('code', dash(row.source)));
    tr.append(source);

    const cmds = document.createElement('td');
    if (row.cmds.length > 0) {
        const list = element('ul', '', {class: 'ir-compile-cmds'});
        row.cmds.forEach((cmd) => {
            const item = document.createElement('li');
            item.append(element('code', cmd.cmd));
            const state = [cmd.status, cmd.ignore ? 'ignored' : null].filter(Boolean).join(', ');
            if (state) {
                item.append(document.createTextNode(' '), element('span', `(${state})`, {class: 'ir-reason'}));
            }
            list.append(item);
        });
        cmds.append(list);
    } else {
        cmds.textContent = '–';
    }
    tr.append(cmds);

    return tr;
}


export function init_compile_list(meta_file_id) {

    const box = document.getElementById('compile-list');
    if (!box) {
        return;
    }

    const rows = document.getElementById('compile-list-rows');
    const count = document.getElementById('compile-list-count');
    const more = document.getElementById('compile-list-more');
    const search = document.getElementById('compile-list-search');

    let next_cursor = null;
    let loaded = false;
    // A late answer of an earlier filter is ignored
    let request = 0;


    async function load(append) {

        const this_request = ++request;
        const params = new URLSearchParams({limit: String(PAGE_SIZE), search: search.value.trim()});
        if (append && next_cursor) {
            params.set('cursor', next_cursor);
        }

        let data;
        try {
            data = await get_json(`/api/v2/deployments/${meta_file_id}/compile-list?${params}`);
        } catch (error) {
            if (error.status !== 401) {
                show_error(error);
            }
            return;
        }
        if (this_request !== request) {
            return;
        }

        if (!append) {
            rows.replaceChildren();
        }
        data.items.forEach((row) => rows.append(row_element(row)));
        next_cursor = data.next_cursor;
        more.hidden = !next_cursor;
        count.textContent = `${rows.children.length} of ${data.total} sources`;
    }


    box.addEventListener('toggle', () => {
        if (box.open && !loaded) {
            loaded = true;
            load(false);
        }
    });

    more.addEventListener('click', () => load(true));

    let timer = null;
    search.addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(() => load(false), SEARCH_DELAY_MS);
    });
}
