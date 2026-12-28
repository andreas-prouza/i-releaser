"""Values of the CSV exports (events, audit log)"""


def safe_cell(value):
    """
    A value which starts with = + - @ could be run as a formula by a spreadsheet: a ' before it makes it a text.
    The values come from users, also from clients which aren't logged in (docs/bugfixes/audit-csv-formulas.md).
    """

    if isinstance(value, str) and value[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + value
    return value
