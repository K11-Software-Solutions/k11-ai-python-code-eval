"""pytest plugin used by the K11 collector to reverse test order or select tests by JUnit ID.

K11_ORDER=reverse reverses the collected items. K11_SELECT holds newline-separated JUnit IDs
(`classname::name`, as in the JUnit XML) and keeps only those items. The ID is derived from the
node ID the same way pytest's junitxml plugin derives classname and name.
"""

import os
import re


def junit_id(nodeid):
    path, bracket, params = nodeid.partition("[")
    names = path.split("::")
    names[0] = re.sub(r"\.py$", "", names[0].replace("/", "."))
    names[-1] += bracket + params
    return f"{'.'.join(names[:-1])}::{names[-1]}"


def pytest_collection_modifyitems(config, items):
    selected = [line for line in os.environ.get("K11_SELECT", "").splitlines() if line]
    if selected:
        wanted = set(selected)
        keep = [item for item in items if junit_id(item.nodeid) in wanted]
        dropped = [item for item in items if junit_id(item.nodeid) not in wanted]
        if dropped:
            config.hook.pytest_deselected(items=dropped)
        items[:] = keep
    if os.environ.get("K11_ORDER") == "reverse":
        items.reverse()
