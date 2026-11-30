import re

import django
from django import template
from django.utils.safestring import mark_safe


register = template.Library()

# Django 6.1 renders the admin breadcrumbs as an ordered list
OL_BREADCRUMBS = django.VERSION >= (6, 1)


@register.tag
def breadcrumbs(parser, token):
    """
    Renders the ``<li>`` items between ``{% breadcrumbs %}`` and
    ``{% endbreadcrumbs %}`` using the markup of the running Django version
    """
    nodelist = parser.parse(("endbreadcrumbs",))
    parser.delete_first_token()
    return BreadcrumbsNode(nodelist)


class BreadcrumbsNode(template.Node):
    def __init__(self, nodelist):
        self.nodelist = nodelist

    def render(self, context):
        html = self.nodelist.render(context)
        if OL_BREADCRUMBS:
            return mark_safe(f'<ol class="breadcrumbs">{html}</ol>')
        items = re.findall(r"<li[^>]*>(.*?)</li>", html, re.DOTALL)
        joined = " &rsaquo; ".join(item.strip() for item in items)
        return mark_safe(f'<div class="breadcrumbs">{joined}</div>')
