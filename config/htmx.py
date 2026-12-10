from django.http import HttpResponse


class HtmxRedirectMiddleware:
    """Send an htmx request's redirect to the browser as a page load.

    htmx follows a 3xx with XHR and swaps the target page's HTML into the
    element that asked: a session that ended turned the login page into a chunk
    of the listing the visitor clicked. When the request came from htmx and the
    view answered with a redirect, reply with `204 No Content` and an
    `HX-Redirect` header, which makes htmx navigate to the location instead.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not request.headers.get("HX-Request"):
            return response
        if not 300 <= response.status_code < 400:
            return response
        location = response.get("Location") if hasattr(response, "get") else None
        if not location:
            return response
        redirect = HttpResponse(status=204)
        redirect["HX-Redirect"] = location
        return redirect
