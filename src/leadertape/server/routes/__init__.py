"""The API's endpoints, a module for each area. Each has `add(app, shared)`, which puts its endpoints on the app: `shared`
is what the areas share (server/shared.py), and what an area alone uses is its own, made in its `add`.

They're put on the app itself, not on an APIRouter that's then included: a recent FastAPI keeps an included router as one
entry in `app.routes`, and the tests that look at every endpoint (the token each needs, the shape each answers with)
wouldn't see those inside."""

from . import activity, files, listening, new_rip, recording, rip, settings

# In the order they're put on the app. `rip` is before `new_rip`: both have /api/jobs (GET and POST), and the first is
# the one a refused method (405) names.
AREAS = (activity, settings, rip, new_rip, listening, files, recording)
