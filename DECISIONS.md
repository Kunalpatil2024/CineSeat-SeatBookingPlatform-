# Architecture decisions

- Keep the FastAPI entry point, route registration, persistence setup, models,
  validation, and seat/hold operations in separate modules.
- Use SQLite through SQLAlchemy; do not create database tables or seed data
  until the model and data requirements are defined.
- Keep the frontend as plain HTML, CSS, and JavaScript for the requested stack.
- Defer booking behavior and seat/hold rules until they are explicitly designed.
- No source `seats.json` was present when this scaffold was created. The new
  file is an empty JSON object rather than guessed seat-layout data.
