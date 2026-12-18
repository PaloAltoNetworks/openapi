"""PyYAML's safe_load / safe_dump, on libyaml when it is available.

yaml.safe_load and yaml.safe_dump always use PyYAML's pure-Python parser and
emitter, even when the C extension is installed. On the 540 KB openapi.yaml that
is most of the build's run time. The C versions produce the same documents and
the same output, about 5x faster. Every script imports this as `yaml`.
"""

from __future__ import annotations

import yaml

try:
    from yaml import CSafeDumper as _Dumper, CSafeLoader as _Loader
except ImportError:  # PyYAML built without libyaml: same results, just slower
    from yaml import SafeDumper as _Dumper, SafeLoader as _Loader


def safe_load(stream):
    return yaml.load(stream, Loader=_Loader)


def safe_dump(data, stream=None, **kwargs):
    return yaml.dump(data, stream, Dumper=_Dumper, **kwargs)
