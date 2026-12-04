"""
Which sub-steps of the steps panel are open (docs/features/web-ui-collapse-sub-steps.md).

Without the modules of the app: the tests load it alone.
"""



def started(step: dict) -> bool:
    return step['status'] != 'new' or any(s['status'] != 'new' for s in all_sub_steps(step))



def unfinished(step: dict) -> bool:
    return step['status'] == 'in process' or any(s['status'] != 'finished' for s in all_sub_steps(step))



def all_sub_steps(step: dict) -> list[dict]:
    result = []
    for s in steps_of(step['sub_steps']):
        result.append(s)
        result += all_sub_steps(s)
    return result



def steps_of(items: list[dict]) -> list[dict]:
    """The steps of a list of items (steps, groups, folded rows), without their sub-steps"""

    result = []
    for item in items:
        if item['kind'] == 'step':
            result.append(item)
        else:
            result += steps_of(item['items'])
    return result



def open_current_sub_steps(items: list[dict]) -> None:
    """
    All sub-steps are collapsed (`sub_open`), except those of the step where the stage is now: the last step
    whose sub-steps have started, if they aren't all finished. Within them the same rule, one level after the other.
    """

    steps = steps_of(items)
    for step in steps:
        for s in [step] + all_sub_steps(step):
            s['sub_open'] = False

    current = [step for step in steps if step['sub_steps'] and started(step)]
    if current and unfinished(current[-1]):
        current[-1]['sub_open'] = True
        open_current_sub_steps(current[-1]['sub_steps'])
