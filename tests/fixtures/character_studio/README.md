# Character Studio test fixtures

Tracked copies of the canonical Aria portraits used by the Character Studio
integration tests. They live here (inside the Backend submodule) because
`resources/generated_content/` is gitignored, so fixtures kept there cannot be
reproduced in another checkout or in CI.

| File | Used by |
| ---- | ------- |
| `aria_canonical_front.png` | `tests/test_character_studio.py`, `tests/test_character_studio_e2e.py`, `tests/test_character_studio_aria_rest_e2e.py`, `scripts/run_tool_verification.py` |
| `aria_canonical_three_quarter.png` | `tests/test_character_studio.py` |

## Requirements

- 1024×1024 PNG, real photograph-like portrait.
- Exactly one detectable face (the insightface `buffalo_l` encoder the suite's
  evaluator uses); `test_create_reference_asset_then_approve` asserts the front
  image reports `1024×1024`, and `test_evaluate_reference_asset` needs the face
  embedding to succeed.
- The front and three-quarter images depict the same subject.

## Provenance

The originals were produced by the local photoshoot drivers (now
`run_aria_gallery.py`, which needs a prompt JSON that is not in this checkout)
and previously lived under
`resources/generated_content/aria_photoshoot/canonical_candidates/zimage/aria_canonical/`.
The tracked copies are studio-portrait stand-ins for that subject; they are
reproducible fixtures, not pipeline output to be regenerated in place.

## Regenerating (only if a fixture is lost)

Any 1024×1024 PNG portrait with a single clear face can refresh these files.
Verify a replacement before committing:

```bash
cd "Backend Monorepo/Backend"
.venv/bin/python - <<'PY'
import cv2
from insightface.app import FaceAnalysis

app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
app.prepare(ctx_id=-1, det_size=(640, 640))
for name in ("aria_canonical_front.png", "aria_canonical_three_quarter.png"):
    path = f"tests/fixtures/character_studio/{name}"
    print(name, cv2.imread(path).shape[:2], "faces:", len(app.get(cv2.imread(path))))
PY
```

`test_reference_fixture_exists_on_disk` and the e2e suites assert the files are
present, so a missing or replaced fixture fails loudly rather than skipping.
