"""Emit a CycloneDX inventory of the Python environment used to build the executable."""
import json
import platform
from importlib.metadata import distributions

components = [{"type": "application", "name": "CPython", "version": platform.python_version()}]
for dist in distributions():
    components.append({"type": "library", "name": dist.metadata["Name"], "version": dist.version})
print(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
                  "components": sorted(components, key=lambda item: item["name"])}, indent=2))
