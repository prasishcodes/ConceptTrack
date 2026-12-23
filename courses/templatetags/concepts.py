from django import template

register = template.Library()


@register.filter
def pct(value):
    return "–" if value in (None, "") else f"{value:.0f}%"


@register.filter
def points(value):
    return "–" if value is None else f"{value:+.0f} points"


@register.filter
def raw(value):
    """A number CSS can read, whatever the page language."""
    return "0" if value is None else f"{value:.1f}"


@register.filter
def band_label(value):
    return {"low": "Low confusion", "moderate": "Moderate", "high": "High confusion"}.get(value, "No data")


@register.simple_tag(takes_context=True)
def here(context, *names):
    """aria-current for a navigation link when one of these pages is open."""
    match = getattr(context.get("request"), "resolver_match", None)
    if not match:
        return ""
    current = f"{match.url_name}:{match.kwargs['kind']}" if "kind" in match.kwargs else match.url_name
    return 'aria-current=page' if current in names else ""
