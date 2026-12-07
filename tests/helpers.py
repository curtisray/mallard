import json

URL = "https://docs.google.com/forms/d/e/FIXTURE_FORM_ID/viewform"


def question(field=101, label="Full name", kind=0, choices=None, required=True, validation=None):
    options = [[c, None, None, None, 0] for c in choices] if choices else None
    return [field + 1000, label, None, kind, [[field, options, int(required), None, validation]]]


def html(questions=None, confirmation="Submission received.", title="Fixture form"):
    body = [None] * 9
    body[1] = questions if questions is not None else [question()]
    body[2] = [confirmation, 0, 0, 1]
    body[8] = title
    data = [None, body]
    return ('<html><form action="' + URL.replace('/viewform', '/formResponse') + '">'
            '<input type="hidden" name="fbzx" value="TOKEN"><input type="hidden" name="pageHistory" value="0">'
            '</form><script>var FB_PUBLIC_LOAD_DATA_ = ' + json.dumps(data) + ';</script></html>')
