"""Tool text boundaries and source-field citation provenance."""
from html import escape
import json
import re


def tool_evidence(value):
    # Only tool-produced source fields establish provenance. Arbitrary links in
    # issue bodies, titles or CONTRIBUTING text must not authorize citations.
    rows = value if isinstance(value, list) else [value]
    urls = sorted({row['html_url'] for row in rows
                   if isinstance(row, dict) and isinstance(row.get('html_url'), str)
                   and re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[^\s"<>]*)?',
                                    row['html_url'])})
    content = '<untrusted_github_content>\n' + escape(json.dumps(value, ensure_ascii=False), quote=False)
    return content + '\n</untrusted_github_content>', urls
