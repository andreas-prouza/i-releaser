"""
Search text of a deployment (docs/features/mcp-server.md#search-of-deployments, S2).

The custom data is stored compressed (compression.py), so SQL can't search it. The column `meta_files.search_text`
holds its values as plain text: written with the custom data, searched with LIKE by `deployment_list_data.get_page`.
"""

# Characters at most: enough for the values of an OBI build (package, branch, commit, ticket), not the whole custom data
MAX_LENGTH = 4096

# Not searched: the compile list, which deployments created before docs/bugfixes/compile-list-over-custom-data-limit.md
# have in their custom data. It can be far larger than MAX_LENGTH and would push the ticket out of the search text.
SKIPPED_KEYS = ('compiles',)



def get_values(data) -> list[str]:
    """The texts and numbers of JSON at any depth, in their order. Not the names of the fields, not true/false/null."""

    if isinstance(data, dict):
        return [value for item in data.values() for value in get_values(item)]

    if isinstance(data, list):
        return [value for item in data for value in get_values(item)]

    # bool is an int in Python
    if isinstance(data, bool) or data is None:
        return []

    if isinstance(data, (str, int, float)):
        text = str(data).strip()
        return [text] if text else []

    return []



def get_search_text(custom_data) -> str|None:
    """
    The search text of custom data: its values in lower case, one per line, at most MAX_LENGTH characters.

    Short values first: a ticket, a branch or a commit is short, and the cut at MAX_LENGTH must not drop it
    because a long value (a description, a list) comes before it in the custom data.

    Returns:
        str|None: None without values
    """

    if isinstance(custom_data, dict):
        custom_data = {key: value for key, value in custom_data.items() if key not in SKIPPED_KEYS}

    # Each value once (the name of the build package is often the branch); sorted() keeps the order of values of the same length
    values = sorted(dict.fromkeys(value.lower() for value in get_values(custom_data)), key=len)

    text = '\n'.join(values)[:MAX_LENGTH]
    return text or None
