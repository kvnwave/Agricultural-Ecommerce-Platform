"""Shared pieces for the staff screens that render inside the control panel.

The staff pages are ordinary Django views, not admin views, but they live under
the admin path and use the admin's shell: `admin.site.each_context(request)`
supplies the site labels, the sidebar and the permissions the theme expects, so
a page opened from the panel never leaves it.
"""

from django.contrib import admin
from django.shortcuts import render


def panel(request, template, context=None, status=200):
    """Render one staff page inside the control panel's chrome."""

    data = admin.site.each_context(request)
    data.update(context or {})
    return render(request, template, data, status=status)
