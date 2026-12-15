"""
Search text of a deployment (docs/features/mcp-server.md#search-of-deployments, S2).

The custom data is stored compressed (compression.py), so SQL can't search it. The column `meta_files.search_text`
holds its values as plain text: written with the custom data, searched with LIKE by `deployment_list_data.get_page`.
"""

# Characters at most: enough for the values of an OBI build (package, branch, commit, ticket), not the whole custom data
MAX_LENGTH = 4096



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

    Returns:
        str|None: None without values
    """

    text = '\n'.join(value.lower() for value in get_values(custom_data))[:MAX_LENGTH]
    return text or None
