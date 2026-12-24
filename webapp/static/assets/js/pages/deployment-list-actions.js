/*
 * Cancel and delete the selected deployments of the list (docs/features/web-ui-list-actions.md)
 *
 * Each row has `reasons`: {cancel, delete}, why the action isn't possible (null: possible). The server checks it again.
 * A selection may contain deployments for which the action isn't possible: the dialog names them, they are left out.
 * A button with data-reason stays disabled: the user has its permission for no workflow of the list.
 * bootstrap-table clears the selection when the page, the filter or the search changes: no row which isn't visible is selected.
 */
import { delete_json, post_json } from '../app/api.js';
import { confirm_action, reload_with_toast, show_error } from '../app/dialogs.js';
import { element, on_action } from '../app/dom.js';


const ACTIONS = {
    cancel: {
        label: 'Cancel',
        confirm: 'Cancel deployments',
        keep: 'Keep them',
        done: 'canceled',
        text: "They can't be continued afterwards. A stage which is running is not stopped.",
        send: (id) => post_json(`/api/cancel_deployment/${id}`),
    },
    delete: {
        label: 'Delete',
        confirm: 'Delete deployments',
        keep: 'Keep them',
        done: 'deleted',
        text: "They are removed with their history, logs and files. This can't be undone.",
        send: (id) => delete_json(`/api/v2/deployments/${id}`),
    },
};

const SELECTION_EVENTS = ['check', 'uncheck', 'check-all', 'uncheck-all', 'check-some', 'uncheck-some', 'post-body']
    .map((name) => `${name}.bs.table`).join(' ');


function button_of(name) {
    return document.querySelector(`[data-action="${name}-deployments"]`);
}


function count_text(count) {
    return `${count} deployment${count === 1 ? '' : 's'}`;
}


/** The user has the permission for at least one of the buttons */
export function has_actions() {
    return Object.keys(ACTIONS).some((name) => button_of(name) && !button_of(name).dataset.reason);
}


function update_button(name, selected) {

    const button = button_of(name);
    if (!button || button.dataset.reason) {
        return;
    }

    const possible = selected.filter((row) => !row.reasons[name]);
    button.querySelector('span').textContent = possible.length ? `${ACTIONS[name].label} (${possible.length})` : ACTIONS[name].label;

    button.classList.toggle('ir-not-allowed', !possible.length);
    if (possible.length) {
        button.removeAttribute('aria-disabled');
        button.removeAttribute('title');
    } else {
        button.setAttribute('aria-disabled', 'true');
        button.title = selected.length ? [...new Set(selected.map((row) => row.reasons[name]))].join('\n') : 'Select deployments first';
    }
}


function dialog_content(name, possible, skipped) {

    const content = document.createElement('div');
    content.append(element('p', possible.map((row) => `Version ${row.version}`).join(', ')), element('p', ACTIONS[name].text));

    if (skipped.length) {
        content.append(element('p', 'Not possible, left out:'));
        const list = element('ul', '', {class: 'text-start'});
        list.append(...skipped.map((row) => element('li', `Version ${row.version}: ${row.reasons[name]}`)));
        content.append(list);
    }

    return content;
}


async function run(name, selected) {

    const action = ACTIONS[name];
    const possible = selected.filter((row) => !row.reasons[name]);
    const skipped = selected.filter((row) => row.reasons[name]);
    const waiting = [...possible];
    const failed = [];

    // One after the other. With a step-up the dialog calls it again: it continues with the ones which are left.
    async function send_all() {
        while (waiting.length) {
            try {
                await action.send(waiting[0].id);
            } catch (error) {
                if (error?.status === 401 || error?.data?.step_up) {
                    throw error;
                }
                failed.push(`Version ${waiting[0].version}: ${error?.message || error}`);
            }
            waiting.shift();
        }
        return true;
    }

    const result = await confirm_action({
        title: `${action.label} ${count_text(possible.length)}?`,
        html: dialog_content(name, possible, skipped),
        confirm: action.confirm,
        cancel: action.keep,
        danger: true,
        action: send_all,
    });

    if (!result) {
        return;
    }
    if (failed.length) {
        await show_error(failed.join('; '), `${count_text(failed.length)} not ${action.done}`);
        location.reload();
        return;
    }
    reload_with_toast(`${count_text(possible.length)} ${action.done}`);
}


export function init_actions($table) {

    const get_selected = () => $table.bootstrapTable('getSelections');
    const update = () => Object.keys(ACTIONS).forEach((name) => update_button(name, get_selected()));

    if (!has_actions()) {
        return;
    }

    $table.on(SELECTION_EVENTS, update);
    update();

    for (const name of Object.keys(ACTIONS)) {
        on_action(`${name}-deployments`, () => run(name, get_selected()));
    }
}
