# Repository instructions

- Integrate every new user-facing setup feature or script with `./setup` in the
  same change by default. Add or update its package manifest under `packages/`
  and use a native method or a named recipe for the operation.
- Keep helpers, hooks, payloads and assets reachable through the recipe that
  uses them. If a user-facing operation needs a standalone entry point, document
  the exception and its reason in the relevant package guide.
- Use `./setup` in user-facing command examples. Document the supported host OSes,
  prerequisites, inputs and effects. Preserve preview by default and require
  `--apply` for execution. Use explicit named workflows for destructive or
  one-off operations.
- Follow [Maintaining packages and recipes](docs/maintaining.md). Preview new
  recipes, run `./setup validate`, and regenerate `docs/packages.md` when the
  catalog changes.
