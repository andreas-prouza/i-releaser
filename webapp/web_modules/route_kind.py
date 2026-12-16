"""
Whether a route reads or writes (docs/bugfixes/token-scope-by-http-method.md).

The HTTP method doesn't tell it: `POST` also reads (e.g. `get_meta_file_json`), and the v1 actions still accept `GET` for
API clients. So each route declares its kind next to its function:

    @route_kind.read
    def show_details_by_id(request: Request, meta_file_id: int): ...

    @route_kind.write
    def cancel_deployment(request: Request, meta_file_id: int): ...

* A token with the scope `read` may only call `read` routes (WebMiddleware.check_session).
* With a session cookie, a `write` route needs an `Origin` or `Referer` of the own host, also with `GET` (CSRF).
* A route of the web app without a declaration counts as `write` (deny by default; a test checks that each has one).
* A custom route without a declaration keeps the rule by its method for now (`GET`, `HEAD`, `OPTIONS`: `read`), with a
  warning on the settings page. With the next major version it counts as `write`.
"""
import logging

from starlette.routing import BaseRoute, Match


READ = 'read'
WRITE = 'write'

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')

ATTRIBUTE = 'route_kind'

# The routes of webapp/custom/routes/ (index.load_custom_routes): without a declaration they keep the rule by the method
_custom_routes: list[BaseRoute] = []



def read(function):
    """The route changes no data. The own session (e.g. the selected project) and the audit entry of a viewed page count as reading."""
    setattr(function, ATTRIBUTE, READ)
    return function



def write(function):
    setattr(function, ATTRIBUTE, WRITE)
    return function



def get_declared_kind(route: BaseRoute) -> str|None:
    return getattr(getattr(route, 'endpoint', None), ATTRIBUTE, None)



def add_custom_routes(routes: list[BaseRoute], module_name: str) -> None:
    """Routes of a custom route file. Those without a declaration are logged and shown on the settings page."""

    _custom_routes.extend(routes)

    for route in routes:
        if get_declared_kind(route) is None:
            logging.warning(f"Custom route {get_route_text(route)} of {module_name}.py doesn't declare whether it reads or writes "
                            "(@route_kind.read or @route_kind.write): its HTTP method decides. Declare it: with the next major version it counts as write.")



def get_route_text(route: BaseRoute) -> str:
    return f"{' '.join(sorted(getattr(route, 'methods', None) or []))} {getattr(route, 'path', '?')}".strip()



def get_undeclared_custom_routes() -> list[str]:
    """For the settings page"""
    return [get_route_text(route) for route in _custom_routes if get_declared_kind(route) is None]



def is_custom(route: BaseRoute) -> bool:
    return any(route is custom for custom in _custom_routes)



def find_route(routes: list[BaseRoute], scope: dict) -> BaseRoute|None:
    """The route which handles the request, as the router finds it. None: no route has this path and method (the router answers 404 or 405)."""

    for route in routes:
        match, _ = route.matches(scope)
        if match == Match.FULL:
            return route

    return None



def get_kind(route: BaseRoute, method: str) -> str:
    """`read` or `write`: the declaration, else for a custom route its method, else `write`"""

    kind = get_declared_kind(route)
    if kind is not None:
        return kind

    if is_custom(route):
        return READ if method in SAFE_METHODS else WRITE

    return WRITE
