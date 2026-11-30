---
name: workspace-check
description: Check edited Python files, notebooks and Nix files with the devenv linters and return diagnostics; explicitly format Python only when requested.
---

Run in the Prime Python kernel after editing, passing paths relative to the workspace root (or give `root` explicitly when in a subdirectory):

```python
print(await workspace_check(["src/example.py", "module.nix"]))
```

Python and notebooks use Ruff; Nix uses Statix and Deadnix without fixes. To format one Python source or stub file explicitly, use `format_python=True`; this is not an automatic hook. Check the returned diagnostics and exit codes, correct relevant problems, then recheck. Use the repository's own tests as well.
